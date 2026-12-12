#!/usr/bin/env python3
"""Measure CW or steady FM transmitters from saved receiver IQ."""

import argparse
import math
from pathlib import Path

import numpy as np

from offline_measure import capture_blocks, fingerprint, measure_iq, save_json
from receiver_measure import BLOCK_SIZE, CONDITIONS, check_conditions, load_metadata


def signal_metrics(path, metadata, channel):
    last = None
    power = total = squares = 0.0
    minimum, maximum = math.inf, -math.inf
    count = 0
    rate = metadata["sample_rate_hz"]
    for _, samples in capture_blocks(path, metadata, channel, BLOCK_SIZE):
        if np.any(samples == 0):
            raise ValueError("Use a steady keyed signal without zero-amplitude samples")
        power += float(np.sum(abs(samples) ** 2))
        pairs = samples[1:] * samples[:-1].conj()
        if last is not None:
            pairs = np.r_[samples[0] * last.conjugate(), pairs]
        last = samples[-1]
        if pairs.size:
            phase_hz = np.angle(pairs) * (rate / (2 * np.pi))
            count += phase_hz.size
            total += float(phase_hz.sum())
            squares += float(np.sum(phase_hz**2))
            minimum = min(minimum, float(phase_hz.min()))
            maximum = max(maximum, float(phase_hz.max()))
    if not count or power <= 0:
        raise ValueError("A nonzero transmitter signal of at least two samples is required")
    mean = total / count
    return {
        "power_dbfs": 10 * math.log10(power / metadata["sample_count"]),
        "carrier_offset_hz": mean,
        "positive_deviation_hz": maximum - mean,
        "negative_deviation_hz": mean - minimum,
        "rms_deviation_hz": math.sqrt(max(0, squares / count - mean**2)),
    }


def measure(iq, sidecar, channel, expected_rf, segment_size, reference=None):
    if segment_size < 4 or not math.isfinite(expected_rf) or expected_rf <= 0:
        raise ValueError("Require a positive nominal RF frequency and at least four samples per FFT")
    metadata = load_metadata(sidecar)
    metrics = signal_metrics(iq, metadata, channel)
    centre = metadata["centre_frequency_hz"]
    if not math.isfinite(centre) or centre <= 0:
        raise ValueError("Require a positive capture centre frequency")
    # Subtract the large RF frequencies before adding the fitted offset.
    metrics["frequency_error_hz"] = (centre - expected_rf) + metrics["carrier_offset_hz"]
    metrics["estimated_carrier_hz"] = centre + metrics["carrier_offset_hz"]
    frequencies, psd, diagnostics = measure_iq(iq, metadata, channel, segment_size)
    bin_width = float(frequencies[1] - frequencies[0])
    edges = np.r_[frequencies - bin_width / 2, frequencies[-1] + bin_width / 2]
    cdf = np.r_[0, np.cumsum(psd)]
    lower, upper = np.interp([0.005, 0.995], cdf / cdf[-1], edges)
    metrics.update({
        "occupied_bandwidth_99_hz": float(upper - lower),
        "occupied_band_edges_offset_hz": [float(lower), float(upper)],
        "spectrum_bin_width_hz": bin_width,
        "spectrum_segments": diagnostics["psd_segments"],
        "sc16_rail_counts": diagnostics["sc16_rail_counts"],
    })
    inputs = [fingerprint(path) for path in (iq, sidecar)]
    if reference is not None:
        ref_iq, ref_sidecar = reference
        ref = load_metadata(ref_sidecar)
        fields = tuple(key for key in CONDITIONS if key != "stimulus_id")
        check_conditions(metadata, ref, (*fields, "fpga_sha256", "uhd_version"))
        ref_power = signal_metrics(ref_iq, ref, channel)["power_dbfs"]
        metrics["reference_power_dbfs"] = ref_power
        metrics["relative_power_db"] = metrics["power_dbfs"] - ref_power
        inputs.extend(fingerprint(path) for path in reference)
    return {
        "channel": channel, "expected_carrier_hz": expected_rf,
        "capture_metadata": metadata, "metrics": metrics, "inputs": inputs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iq", type=Path)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("output", type=Path, help="New report directory")
    parser.add_argument("--expected-rf", type=float, required=True)
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--fft-size", type=int, default=4096)
    parser.add_argument("--reference", type=Path, nargs=2, metavar=("IQ", "SIDECAR"))
    args = parser.parse_args()
    try:
        result = measure(args.iq, args.sidecar, args.channel, args.expected_rf,
                         args.fft_size, args.reference)
        args.output.mkdir()
        save_json(args.output / "transmitter.json", result)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
