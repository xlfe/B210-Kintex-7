#!/usr/bin/env python3
"""Find Mode S preambles and export soft pulse-pair decisions from IQ."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.signal import find_peaks

from b210_dpsk import capture_spans
from offline_measure import capture_blocks, validate_capture_metadata


PULSES = (0, 2, 7, 9)
QUIET = tuple(i for i in range(16) if i not in PULSES)


def detect(values, half_chip, min_ratio):
    """Yield preamble index, pulse-to-quiet ratio and PPM confidence."""
    preamble = 16 * half_chip
    if values.size < preamble:
        return
    power = abs(values) ** 2
    prefix = np.r_[0.0, np.cumsum(power)]
    means = (prefix[half_chip:] - prefix[:-half_chip]) / half_chip
    count = power.size - preamble + 1
    pulse = np.array([means[i * half_chip:i * half_chip + count] for i in PULSES])
    quiet = np.array([means[i * half_chip:i * half_chip + count] for i in QUIET])
    # Require each expected pulse to exceed the strongest empty chip.
    # Rank surviving starts by balanced on/off power correlation.
    limits = np.finfo(float)
    floor = limits.eps * pulse.max(axis=0) + limits.tiny
    ratios = pulse.min(axis=0) / np.maximum(quiet.max(axis=0), floor)
    correlation = pulse.mean(axis=0) - quiet.mean(axis=0)
    metric = np.where(ratios >= min_ratio, correlation, 0)
    indices, _ = find_peaks(np.r_[0, metric, 0], height=(0, None), distance=preamble)
    for index in indices - 1:
        start = int(index) + preamble
        bits = min(112, (power.size - start) // (2 * half_chip))
        first = means[start:start + 2 * half_chip * bits:2 * half_chip]
        second = means[start + half_chip:start + 2 * half_chip * bits:2 * half_chip]
        yield int(index), float(ratios[index]), first - second


def decode(iq, metadata, channel, block_size, min_ratio):
    validate_capture_metadata(metadata)
    samples = metadata["sample_rate_hz"] / 2_000_000
    if samples < 2 or not samples.is_integer():
        raise ValueError("Require an IQ rate that is an integer multiple of 2 MHz, at least 4 MHz")
    if not np.isfinite(min_ratio) or min_ratio <= 1 or block_size < 1:
        raise ValueError("Require a finite pulse ratio above 1 and a positive block size")
    half_chip = int(samples)
    blocks = capture_blocks(iq, metadata, channel, block_size)
    for start, values in capture_spans(blocks, metadata["discontinuities"]):
        for index, ratio, soft in detect(values, half_chip, min_ratio):
            yield {
                "first_input_sample_index": start + index,
                "first_payload_sample_index": start + index + 16 * half_chip,
                "pulse_to_quiet_power_ratio": ratio,
                "ppm_power_differences": soft.tolist(),
            }


def extended_squitters(candidates):
    """Select complete DF17/DF18 frames with valid direct parity."""
    polynomial = 0x1FFF409
    for candidate in candidates:
        soft = np.asarray(candidate["ppm_power_differences"])
        if soft.size != 112 or np.any(soft == 0):
            continue
        frame = np.packbits(soft > 0).tobytes()
        downlink_format = frame[0] >> 3
        if downlink_format not in (17, 18):
            continue
        remainder = int.from_bytes(frame, "big")
        while remainder.bit_length() > 24:
            remainder ^= polynomial << (remainder.bit_length() - 25)
        if remainder == 0:
            yield {
                **candidate,
                "downlink_format": downlink_format,
                "frame_hex": frame.hex().upper(),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iq", type=Path)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("output", type=Path, help="New JSONL file")
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--block-size", type=int, default=65536)
    parser.add_argument("--min-ratio", type=float, default=2)
    parser.add_argument("--extended-squitters", action="store_true",
                        help="Emit only complete DF17/DF18 frames with valid parity")
    args = parser.parse_args()
    try:
        metadata = json.loads(args.sidecar.read_text())
        candidates = decode(args.iq, metadata, args.channel, args.block_size, args.min_ratio)
        if args.extended_squitters:
            candidates = extended_squitters(candidates)
        header = {"capture_metadata": metadata, "channel": args.channel,
                  "min_pulse_to_quiet_power_ratio": args.min_ratio}
        if args.extended_squitters:
            header["extended_squitters_only"] = True
        with args.output.open("x") as output:
            output.write(json.dumps(header) + "\n")
            for candidate in candidates:
                output.write(json.dumps(candidate) + "\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
