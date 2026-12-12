#!/usr/bin/env python3
"""Recover differential PSK symbols from an offline narrowband IQ capture."""

import argparse
import json
from pathlib import Path

import numpy as np

from fractional_symbols import acquire, acquire_clock
from offline_measure import capture_blocks, validate_capture_metadata


ALPHABETS = {
    "dbpsk": (0, 180),
    "dqpsk": (0, 90, 180, -90),
    "pi4-dqpsk": (45, 135, -135, -45),
}


def recover(iq, period, phase_steps):
    """Acquire one integer timing phase per span using mean symbol energy."""
    count = (iq.size - period + 1) // period
    if count < 4:
        return None
    prefix = np.r_[0j, np.cumsum(iq)]
    matched = (prefix[period:] - prefix[:-period]) / period
    trials = matched[:count * period].reshape(count, period)
    phase = int(np.mean(abs(trials) ** 2, axis=0).argmax())
    symbols = matched[phase::period]
    return phase + period, project(symbols, phase_steps)


def project(symbols, phase_steps):
    differential = symbols[1:] * symbols[:-1].conj()
    references = np.exp(1j * np.deg2rad(phase_steps))
    return (differential[:, None] * references.conj()).real


def energy_cost(values):
    return -np.mean(abs(values) ** 2)


def recover_fractional(iq, period, phase_steps):
    result = acquire(iq, period, energy_cost)
    if result is None:
        return None
    phase, symbols = result
    return phase + period, project(symbols, phase_steps)


def capture_spans(blocks, discontinuities):
    boundaries = set(discontinuities)
    chunks = []
    start = 0
    for offset, values in blocks:
        if offset in boundaries and chunks:
            yield start, np.concatenate(chunks)
            chunks.clear()
            start = offset
        chunks.append(values)
    if chunks:
        yield start, np.concatenate(chunks)


def decode(iq, metadata, channel, symbol_rate, mode, carrier_offset, block_size, *, max_clock_ppm=0):
    validate_capture_metadata(metadata)
    rate = metadata["sample_rate_hz"]
    if not 0 <= max_clock_ppm < 1e6:
        raise ValueError("Symbol clock bound must be finite and in [0, 1000000) ppm")
    if not np.isfinite(symbol_rate) or symbol_rate <= 0 or block_size < 1:
        raise ValueError("Require a positive symbol rate and block size")
    period = rate / symbol_rate
    if not np.isfinite(period) or period < 2:
        raise ValueError("Require at least two IQ samples per symbol")
    if not abs(carrier_offset) < rate / 2:
        raise ValueError("Carrier offset must lie inside IQ Nyquist")
    estimator = recover_fractional
    if period.is_integer():
        estimator = recover
        period = int(period)
    blocks = capture_blocks(iq, metadata, channel, block_size)
    for start, values in capture_spans(blocks, metadata["discontinuities"]):
        if carrier_offset:
            values *= np.exp(-2j * np.pi * carrier_offset / rate * np.arange(values.size))
        fitted_period = period
        if max_clock_ppm:
            fit = acquire_clock(values, period, max_clock_ppm, energy_cost)
            if fit is None:
                continue
            phase, fitted_period, matched = fit
            first = phase + fitted_period
            scores = project(matched, ALPHABETS[mode])
        else:
            result = estimator(values, period, ALPHABETS[mode])
            if result is None:
                continue
            first, scores = result
        yield {
            "first_input_sample_index": start + first,
            "samples_per_symbol": fitted_period,
            "symbol_indices": scores.argmax(axis=1).tolist(),
            "differential_projections": scores.tolist(),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iq", type=Path)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("output", type=Path, help="New JSONL file")
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--symbol-rate", type=float, required=True)
    parser.add_argument("--mode", choices=ALPHABETS, required=True)
    parser.add_argument("--carrier-offset", type=float, default=0, help="Known offset in Hz")
    parser.add_argument("--block-size", type=int, default=65536)
    parser.add_argument("--max-symbol-clock-ppm", type=float, default=0,
                        help="Fit a fixed symbol period within the given ppm bound")
    args = parser.parse_args()
    try:
        metadata = json.loads(args.sidecar.read_text())
        spans = decode(args.iq, metadata, args.channel, args.symbol_rate,
                       args.mode, args.carrier_offset, args.block_size,
                       max_clock_ppm=args.max_symbol_clock_ppm)
        header = {"capture_metadata": metadata, "channel": args.channel,
                  "symbol_rate": args.symbol_rate, "mode": args.mode,
                  "phase_steps_degrees": ALPHABETS[args.mode],
                  "carrier_offset_hz": args.carrier_offset}
        if args.max_symbol_clock_ppm:
            header["symbol_clock_bound_ppm"] = args.max_symbol_clock_ppm
        with args.output.open("x") as output:
            output.write(json.dumps(header) + "\n")
            for span in spans:
                output.write(json.dumps(span) + "\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
