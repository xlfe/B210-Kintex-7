"""Prepare a synthetic capture and analyse IQ and saved Vivado reports."""

import argparse
from hashlib import file_digest
from importlib.metadata import version
import json
import math
from os import fstat
from pathlib import Path
import platform
import re

from jsonschema import validate
import matplotlib
import numpy as np
from scipy.signal import periodogram

from vivado_reports import report_value, timing_summary

matplotlib.use("Agg")
from matplotlib import pyplot as plt


CAPTURE_SCHEMA = {
    "type": "object",
    "required": [
        "format", "byte_order", "iq_order", "channels", "sample_count",
        "sample_rate_hz", "full_scale", "origin", "discontinuities",
    ],
    "properties": {
        "format": {"enum": ["sc16", "cf32"]},
        "byte_order": {"enum": ["little", "big"]},
        "iq_order": {"enum": ["IQ", "QI"]},
        "channels": {"type": "integer", "minimum": 1},
        "sample_count": {"type": "integer", "minimum": 1},
        "sample_rate_hz": {"type": "number", "exclusiveMinimum": 0},
        "full_scale": {"type": "number", "exclusiveMinimum": 0},
        "centre_frequency_hz": {"type": "number", "minimum": 0},
        "actual_rf_frequency_hz": {"type": "number", "minimum": 0},
        "actual_dsp_frequency_hz": {"type": "number"},
        "lo_offset_requested_hz": {"type": "number"},
        "analogue_bandwidth_hz": {"type": "number", "exclusiveMinimum": 0},
        "gain_db": {"type": "number"},
        "master_clock_rate_hz": {"type": "number", "exclusiveMinimum": 0},
        "clock_source": {"type": "string", "minLength": 1},
        "uhd_version": {"type": "string", "minLength": 1},
        "device_serial": {"type": "string", "minLength": 1},
        "antenna": {"type": "string", "minLength": 1},
        "stimulus_id": {"type": "string", "minLength": 1},
        "device_channel": {"type": "integer", "minimum": 0},
        "requested_sample_count": {"type": "integer", "minimum": 1},
        "automatic_gain_control_requested": {"type": "boolean"},
        "dc_tracking_requested": {"enum": ["default", "on", "off"]},
        "capture_errors": {"type": "array", "items": {"type": "string"}},
        "origin": {"enum": ["synthetic", "hardware"]},
        "discontinuities": {
            "type": "array", "items": {"type": "integer", "minimum": 1},
            "uniqueItems": True,
        },
        "fpga_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
        "overflow_events": {"type": "array"},
    },
    "allOf": [
        {
            "if": {"properties": {"origin": {"const": "synthetic"}}},
            "then": {"required": ["generator", "seed"]},
            "else": {"required": [
                "centre_frequency_hz", "gain_db", "analogue_bandwidth_hz",
                "clock_source", "uhd_version", "fpga_sha256", "overflow_events",
            ]},
        }
    ],
}


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def create_fixture(output):
    output.mkdir()
    count = 32768
    sample_rate = 65536
    tone_hz = 8192
    phase = 2 * np.pi * tone_hz * np.arange(count) / sample_rate
    iq = (0.125 - 0.0625j) + 0.25 * np.exp(1j * phase)
    components = np.column_stack((iq.real, iq.imag))
    np.rint(components * 32768).astype("<i2").tofile(output / "capture.iq")
    save_json(output / "capture.json", {
        "origin": "synthetic", "format": "sc16", "byte_order": "little",
        "iq_order": "IQ", "channels": 1, "sample_count": count,
        "sample_rate_hz": sample_rate, "full_scale": 32768,
        "discontinuities": [], "seed": None,
        "generator": {
            "tone_hz": tone_hz, "amplitude": 0.25, "dc_i": 0.125, "dc_q": -0.0625,
        },
    })


def validate_capture_metadata(metadata):
    validate(metadata, CAPTURE_SCHEMA)
    for name, constraints in CAPTURE_SCHEMA["properties"].items():
        if constraints.get("type") == "number" and name in metadata and not math.isfinite(metadata[name]):
            raise ValueError(f"Capture metadata must have finite {name}")


def capture_blocks(path, metadata, channel, block_size, *, normalise=True):
    validate_capture_metadata(metadata)
    if not 0 <= channel < metadata["channels"]:
        raise ValueError("Channel index is outside the capture")
    count = metadata["sample_count"]
    boundaries = [0, *sorted(metadata["discontinuities"]), count]
    if boundaries[-2] >= count:
        raise ValueError("Discontinuity positions must be inside the capture")
    order = "<" if metadata["byte_order"] == "little" else ">"
    dtype = np.dtype(order + {"sc16": "i2", "cf32": "f4"}[metadata["format"]])
    channels = metadata["channels"]
    components = channels * 2
    i, q = (0, 1) if metadata["iq_order"] == "IQ" else (1, 0)
    with path.open("rb") as source:
        if fstat(source.fileno()).st_size != count * components * dtype.itemsize:
            raise ValueError("IQ length does not match the capture sidecar")
        for start, stop in zip(boundaries, boundaries[1:]):
            for offset in range(start, stop, block_size):
                samples = min(block_size, stop - offset)
                raw = np.fromfile(source, dtype=dtype, count=samples * components)
                if raw.size != samples * components:
                    raise ValueError("IQ length changed during reading")
                block = raw.reshape(samples, channels, 2)[:, channel].astype(np.float64)
                if not np.isfinite(block).all():
                    raise ValueError("IQ capture contains non-finite samples")
                values = block[:, i] + 1j * block[:, q]
                if normalise:
                    values /= metadata["full_scale"]
                yield offset, values


def measure_iq(path, metadata, channel, segment_size):
    dc_sum = 0j
    segments = 0
    density = np.zeros(segment_size)
    rail_counts = (
        dict.fromkeys(("i_min", "i_max", "q_min", "q_max"), 0)
        if metadata["format"] == "sc16" else None
    )
    for _, codes in capture_blocks(path, metadata, channel, segment_size, normalise=False):
        if rail_counts is not None:
            rail_counts["i_min"] += int(np.count_nonzero(codes.real == -32768))
            rail_counts["i_max"] += int(np.count_nonzero(codes.real == 32767))
            rail_counts["q_min"] += int(np.count_nonzero(codes.imag == -32768))
            rail_counts["q_max"] += int(np.count_nonzero(codes.imag == 32767))
        samples = codes / metadata["full_scale"]
        dc_sum += samples.sum()
        if samples.size == segment_size:
            frequencies, psd = periodogram(
                samples, fs=metadata["sample_rate_hz"], window="hann",
                detrend=False, return_onesided=False, scaling="density",
            )
            density += psd
            segments += 1
    if not segments:
        raise ValueError("No complete spectrum segments between discontinuities")
    count = metadata["sample_count"]
    dc = dc_sum / count
    return np.fft.fftshift(frequencies), np.fft.fftshift(density / segments), {
        "channel": channel, "sample_count": count,
        "dc_i": dc.real, "dc_q": dc.imag, "dc_magnitude": abs(dc),
        "sc16_rail_counts": rail_counts,
        "psd_segments": segments, "psd_samples": segments * segment_size,
    }


def measure_reports(directory):
    paths = {
        name: directory / filename for name, filename in {
            "timing": "b200_timing_summary_routed.rpt",
            "utilisation": "b200_utilization_placed.rpt",
            "power": "b200_power_routed.rpt",
            "methodology": "b200_methodology_drc_routed.rpt",
        }.items()
    }
    reports = {name: path.read_text(errors="replace") for name, path in paths.items()}
    utilisation = reports["utilisation"]
    power = reports["power"]
    summary = {
        "vivado_version": reports["timing"].split("Tool Version", 1)[1].splitlines()[0].lstrip(" :"),
        "timing": timing_summary(reports["timing"]),
        "timing_coverage": {
            key: int(count) for key, count in re.findall(r"checking (\w+) \((\d+)\)", reports["timing"])
        },
        "utilisation": {
            key: float(report_value(utilisation, name))
            for key, name in {
                "slice_luts": "Slice LUTs", "bram_tiles": "Block RAM Tile",
                "ramb36e1": "RAMB36E1", "ramb18e1": "RAMB18E1", "dsps": "DSPs",
            }.items()
        },
        "power_estimate_w": float(report_value(power, "Total On-Chip Power (W)")),
        "power_confidence": report_value(power, "Confidence Level"),
        "methodology_findings": [
            {"rule": rule, "severity": severity.strip(), "finding": finding.strip(), "count": int(count)}
            for rule, severity, finding, count in re.findall(
                r"^\|\s*((?:TIMING|CDC|CKBF|LUTAR)-\d+)\s*\|([^|]+)\|([^|]+)\|\s*(\d+)\s*\|",
                reports["methodology"], re.MULTILINE,
            )
        ],
    }
    return summary, list(paths.values())


def fingerprint(path):
    with path.open("rb") as stream:
        return {"path": str(path), "sha256": file_digest(stream, "sha256").hexdigest()}


def analyse(args):
    metadata = json.loads(args.metadata.read_text())
    frequencies, density, iq = measure_iq(args.iq, metadata, args.channel, args.segment_size)
    implementation, reports = measure_reports(args.reports)
    args.output.mkdir()
    np.savetxt(
        args.output / "spectrum.csv", np.column_stack((frequencies, density)),
        delimiter=",", header="frequency_hz,power_fs_squared_per_hz", comments="",
    )
    figure, axis = plt.subplots()
    axis.plot(frequencies, 10 * np.log10(np.maximum(density, np.finfo(float).tiny)))
    axis.set(xlabel="Frequency offset (Hz)", ylabel="PSD (dBFS/Hz)")
    figure.savefig(args.output / "spectrum.png")
    plt.close(figure)
    save_json(args.output / "measurements.json", {"iq": iq, "implementation": implementation})
    save_json(args.output / "manifest.json", {
        "capture": metadata,
        "inputs": [fingerprint(path) for path in [args.iq, args.metadata, *reports]],
        "analysis_script": fingerprint(Path(__file__)),
        "report_parser": fingerprint(Path(__file__).with_name("vivado_reports.py")),
        "tools": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("numpy", "scipy", "matplotlib", "jsonschema")},
        },
        "analysis": {
            "channel": args.channel, "segment_size": args.segment_size,
            "window": "periodic Hann", "overlap": 0, "detrend": False,
            "power_reference": "1 FS squared per Hz; two-sided segment-averaged periodogram",
        },
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    fixture = commands.add_parser("fixture", help="write deterministic synthetic IQ")
    fixture.add_argument("output", type=Path)
    analysis = commands.add_parser("analyse", help="measure IQ and an impl_1 report directory")
    for name in ("iq", "metadata", "reports", "output"):
        analysis.add_argument(name, type=Path)
    analysis.add_argument("--channel", type=int, default=0)
    analysis.add_argument("--segment-size", type=int, default=4096)
    args = parser.parse_args()
    if args.action == "fixture":
        create_fixture(args.output)
    elif args.segment_size < 2:
        parser.error("--segment-size must be at least 2")
    else:
        analyse(args)


if __name__ == "__main__":
    main()
