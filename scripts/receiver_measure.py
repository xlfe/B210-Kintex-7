"""Compare DC or calibrated tone sweeps from saved receiver captures."""

import argparse
import json
import math
from importlib.metadata import version
from pathlib import Path
import platform

import numpy as np

from offline_measure import capture_blocks, fingerprint, save_json, validate_capture_metadata

BLOCK_SIZE = 65536
CONDITIONS = (
    "origin", "sample_rate_hz", "channels", "centre_frequency_hz", "gain_db",
    "actual_rf_frequency_hz", "actual_dsp_frequency_hz", "lo_offset_requested_hz",
    "device_channel", "master_clock_rate_hz", "automatic_gain_control_requested",
    "dc_tracking_requested",
    "analogue_bandwidth_hz", "clock_source", "device_serial", "antenna", "stimulus_id",
)


def load_metadata(path):
    metadata = json.loads(path.read_text())
    if isinstance(metadata, dict):
        count = metadata.get("sample_count")
        if metadata.get("capture_errors") or metadata.get("requested_sample_count", count) != count:
            raise ValueError(f"Completed capture required: {path}")
    validate_capture_metadata(metadata)
    if metadata["discontinuities"] or metadata.get("overflow_events"):
        raise ValueError(f"Contiguous capture required: {path}")
    if metadata["origin"] == "hardware":
        for key in ("device_serial", "antenna", "stimulus_id"):
            if not metadata.get(key):
                raise ValueError(f"Missing hardware capture condition {key}: {path}")
    return metadata


def check_conditions(baseline, candidate, equal_fields):
    differences = [key for key in equal_fields if baseline.get(key) != candidate.get(key)]
    if differences:
        raise ValueError(f"Capture conditions differ: {', '.join(differences)}")


def dc_vector(path, metadata, channel):
    dc = sum(samples.sum() for _, samples in capture_blocks(path, metadata, channel, BLOCK_SIZE))
    dc /= metadata["sample_count"]
    return {"i_fs": dc.real, "q_fs": dc.imag, "magnitude_fs": abs(dc)}


def compare_dc(paths, channel):
    baseline, candidate = map(load_metadata, paths[1::2])
    check_conditions(baseline, candidate, (*CONDITIONS, "sample_count"))
    reference = dc_vector(paths[0], baseline, channel)
    measured = dc_vector(paths[2], candidate, channel)
    fraction = measured["magnitude_fs"] / reference["magnitude_fs"] if reference["magnitude_fs"] else None
    return {
        "evidence": baseline["origin"], "channel": channel,
        "baseline_metadata": baseline, "candidate_metadata": candidate,
        "baseline": reference, "candidate": measured,
        "candidate_to_baseline_ratio": fraction,
        "magnitude_reduction_percent": 100 * (1 - fraction) if fraction is not None else None,
    }


def tone_amplitude(path, metadata, channel, offset_hz):
    rate = metadata["sample_rate_hz"]
    count = metadata["sample_count"]
    if not 0 < abs(offset_hz) < rate / 2 or count * abs(offset_hz) < rate:
        raise ValueError("Tone must be inside Nyquist and span at least one cycle")
    sum_tone = sum_iq = sum_correlation = 0j
    for start, samples in capture_blocks(path, metadata, channel, BLOCK_SIZE):
        phase = 2 * np.pi * offset_hz / rate * (start + np.arange(len(samples)))
        tone = np.exp(1j * phase)
        sum_tone += tone.sum()
        sum_iq += samples.sum()
        sum_correlation += np.vdot(tone, samples)
    # Fit the complex tone and a constant offset jointly. This avoids
    # leaking static DC into a tone estimate for a non-integer cycle count.
    amplitude = abs((sum_correlation - sum_tone.conjugate() * sum_iq / count)
                    / (count - abs(sum_tone) ** 2 / count))
    return amplitude


def measure_sweep(spec_path, channel):
    spec = json.loads(spec_path.read_text())
    measurements = []
    baseline = None
    inputs = [spec_path]
    for point in spec["points"]:
        iq, metadata_path = (spec_path.parent / point[key] for key in ("iq", "metadata"))
        metadata = load_metadata(metadata_path)
        if baseline is None:
            baseline = metadata
        check_conditions(baseline, metadata, CONDITIONS)
        check_conditions(baseline, metadata, ("fpga_sha256", "uhd_version"))
        offset = point["offset_hz"]
        fit_offset = point.get("fit_offset_hz", offset)
        if not 0 < abs(offset) < metadata["sample_rate_hz"] / 2:
            raise ValueError("Nominal sweep offset must be inside Nyquist and non-zero")
        if not offset * fit_offset > 0:
            raise ValueError("Nominal and fitted offsets must have the same sign")
        input_dbm = point["input_dbm"]
        if not math.isfinite(input_dbm):
            raise ValueError("Input level must be finite")
        amplitude = tone_amplitude(iq, metadata, channel, fit_offset)
        inputs.extend((iq, metadata_path))
        floor = None
        noise_keys = {"noise_iq", "noise_metadata"}
        if noise_keys.intersection(point) or metadata["origin"] == "hardware":
            if not noise_keys.issubset(point):
                raise ValueError("Supply both generator-off IQ and metadata paths")
            noise_iq, noise_sidecar = (spec_path.parent / point[key]
                                       for key in ("noise_iq", "noise_metadata"))
            noise_metadata = load_metadata(noise_sidecar)
            check_conditions(metadata, noise_metadata, (
                *CONDITIONS, "sample_count", "fpga_sha256", "uhd_version",
            ))
            floor = tone_amplitude(noise_iq, noise_metadata, channel, fit_offset)
            inputs.extend((noise_iq, noise_sidecar))
        # Require 10 dB of clearance over the matched generator-off estimate.
        resolved = amplitude > 0 and (floor is None or amplitude >= math.sqrt(10) * floor)
        measured_dbfs = 20 * math.log10(amplitude) if amplitude > 0 else None
        measurements.append({
            "offset_hz": offset, "fit_offset_hz": fit_offset,
            "input_dbm": input_dbm, "tone_dbfs": measured_dbfs,
            "generator_off_dbfs": 20 * math.log10(floor) if floor else None,
            "generator_off_checked": floor is not None,
            "resolved": resolved,
            "response_dbfs_minus_input_dbm": measured_dbfs - input_dbm if resolved else None,
        })

    by_offset = {point["offset_hz"]: point for point in measurements}
    if len(by_offset) != len(measurements) or spec["reference_offset_hz"] not in by_offset:
        raise ValueError("Sweep offsets must be unique and include the reference")
    reference = by_offset[spec["reference_offset_hz"]]["response_dbfs_minus_input_dbm"]
    passband, stopband = spec["passband_edge_hz"], spec["stopband_edge_hz"]
    if not 0 < passband < stopband < baseline["sample_rate_hz"] / 2:
        raise ValueError("Passband and stopband edges must be ordered inside Nyquist")
    if reference is None or abs(spec["reference_offset_hz"]) > passband:
        raise ValueError("The reference must be a resolved tone in the passband")
    for point in measurements:
        gain = point["response_dbfs_minus_input_dbm"]
        point["relative_gain_db"] = gain - reference if gain is not None else None
    pass_values = [p["relative_gain_db"] for p in measurements if abs(p["offset_hz"]) <= passband]
    stop_values = [p["relative_gain_db"] for p in measurements if abs(p["offset_hz"]) >= stopband]
    return {
        "evidence": baseline["origin"], "channel": channel,
        "capture_conditions": {key: baseline.get(key) for key in CONDITIONS},
        "fpga_sha256": baseline.get("fpga_sha256"), "uhd_version": baseline.get("uhd_version"),
        "reference_offset_hz": spec["reference_offset_hz"],
        "passband_edge_hz": passband, "stopband_edge_hz": stopband,
        "passband_measured_points": len(pass_values),
        "stopband_measured_points": len(stop_values),
        "passband_sampled_ripple_db": (
            max(pass_values) - min(pass_values) if len(pass_values) > 1 and None not in pass_values else None
        ),
        "stopband_sampled_rejection_db": -max(stop_values) if stop_values and None not in stop_values else None,
        "points": sorted(measurements, key=lambda point: point["offset_hz"]),
    }, inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    dc = actions.add_parser("dc", help="compare two matched, contiguous captures")
    dc.add_argument("captures", type=Path, nargs=4, metavar="PATH",
                    help="baseline IQ and JSON, then candidate IQ and JSON")
    sweep = actions.add_parser("sweep", help="measure a set of calibrated tone captures")
    sweep.add_argument("spec", type=Path)
    for action in (dc, sweep):
        action.add_argument("output", type=Path)
        action.add_argument("--channel", type=int, default=0)
    args = parser.parse_args()
    if args.action == "dc":
        inputs = args.captures
        metrics = compare_dc(inputs, args.channel)
    else:
        metrics, inputs = measure_sweep(args.spec, args.channel)
    args.output.mkdir()
    save_json(args.output / "measurements.json", metrics)
    save_json(args.output / "manifest.json", {
        "inputs": [fingerprint(path) for path in inputs],
        "analysis_scripts": [
            fingerprint(Path(__file__)),
            fingerprint(Path(__file__).with_name("offline_measure.py")),
        ],
        "tools": {"python": platform.python_version(), "numpy": version("numpy")},
    })


if __name__ == "__main__":
    main()
