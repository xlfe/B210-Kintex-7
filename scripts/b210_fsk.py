#!/usr/bin/env python3
"""Recover rectangular-pulse continuous-phase FSK from a narrowband capture."""

import argparse
import json
from pathlib import Path

import numpy as np

from b210_fm import discriminator_spans
from fractional_symbols import acquire, acquire_clock
from offline_measure import capture_blocks, validate_capture_metadata


def recover(frequency, samples_per_symbol, tones):
    """Return the acquired phase, mean deviation and per-tone squared errors.

    This burst estimator assumes a centred carrier and fixed symbol period.
    The tone order defines the output alphabet.
    """
    # Use the same number of complete windows for every trial phase.
    count = (frequency.size - samples_per_symbol + 1) // samples_per_symbol
    if count < 4:
        return None
    prefix = np.r_[0.0, np.cumsum(frequency)]
    means = (prefix[samples_per_symbol:] - prefix[:-samples_per_symbol]) / samples_per_symbol
    trials = means[:count * samples_per_symbol].reshape(count, samples_per_symbol)
    errors = (trials[:, :, None] - tones) ** 2
    phase = int(errors.min(axis=2).mean(axis=0).argmin())
    selected = means[phase::samples_per_symbol]
    return phase, selected, (selected[:, None] - tones) ** 2


def recover_fractional(frequency, period, tones):
    """Acquire a fractional period using an integrated rectangular pulse fit."""
    result = acquire(frequency, period, lambda means: tone_cost(means, tones))
    if result is None:
        return None
    phase, means = result
    return phase, means, (means[:, None] - tones) ** 2


def tone_cost(means, tones):
    return np.min((means[:, None] - tones) ** 2, axis=1).mean()


def estimate_offset(frequency, period, tones, max_offset):
    """Estimate carrier from the centres of the two occupied outer tones."""
    if frequency.size < 16 * period:
        return None
    width = max(1, round(period / 2))
    integral = np.r_[0.0, np.cumsum(frequency)]
    means = (integral[width:] - integral[:-width]) / width
    low, high = np.quantile(means, [0.05, 0.95])
    nominal_span = tones[-1] - tones[0]
    if abs((high - low) - nominal_span) > nominal_span / 4:
        return None
    offset = float((low + high - tones[0] - tones[-1]) / 2)
    return offset if abs(offset) <= max_offset else None


def decode(iq, metadata, channel, symbol_rate, tones, block_size, *,
           carrier_offset=0, max_carrier_offset=None, max_clock_ppm=0):
    validate_capture_metadata(metadata)
    rate = metadata["sample_rate_hz"]
    if not 0 <= max_clock_ppm < 1e6:
        raise ValueError("Symbol clock bound must be finite and in [0, 1000000) ppm")
    if not np.isfinite(symbol_rate) or symbol_rate <= 0 or block_size < 1:
        raise ValueError("Require a positive symbol rate and block size")
    samples_per_symbol = rate / symbol_rate
    if not np.isfinite(samples_per_symbol) or samples_per_symbol < 2:
        raise ValueError("Require at least two IQ samples per symbol")
    if not abs(carrier_offset) < rate / 2:
        raise ValueError("Carrier offset must lie inside IQ Nyquist")
    if max_carrier_offset is not None and (
            carrier_offset or not np.isfinite(max_carrier_offset) or max_carrier_offset <= 0):
        raise ValueError("Carrier estimation requires a positive finite search bound and no fixed offset")
    integer_period = samples_per_symbol.is_integer()
    if integer_period:
        samples_per_symbol = int(samples_per_symbol)
    tones = np.asarray(tones, dtype=float)
    if (tones.size < 2 or not np.isfinite(tones).all()
            or np.any(np.diff(tones) <= 0) or np.any(abs(tones + carrier_offset) >= rate / 2)):
        raise ValueError("Provide at least two strictly increasing tones within IQ Nyquist")

    if max_carrier_offset is not None and max(abs(tones)) + max_carrier_offset >= rate / 2:
        raise ValueError("Carrier search range puts an outer tone outside IQ Nyquist")
    estimator = recover if integer_period else recover_fractional
    blocks = capture_blocks(iq, metadata, channel, block_size)
    for start, frequency in discriminator_spans(blocks, metadata["discontinuities"], rate):
        offset = carrier_offset
        if max_carrier_offset is not None:
            offset = estimate_offset(frequency, samples_per_symbol, tones, max_carrier_offset)
            if offset is None:
                continue
        period = samples_per_symbol
        corrected = frequency - offset
        if max_clock_ppm:
            fit = acquire_clock(corrected, period, max_clock_ppm, lambda means: tone_cost(means, tones))
            if fit is None:
                continue
            phase, period, means = fit
            errors = (means[:, None] - tones) ** 2
        else:
            result = estimator(corrected, period, tones)
            if result is None:
                continue
            phase, means, errors = result
        yield {
            "carrier_offset_hz": offset,
            "first_input_sample_index": start + phase,
            "samples_per_symbol": period,
            "deviation_hz": means.tolist(),
            "symbol_indices": errors.argmin(axis=1).tolist(),
            "squared_distance_hz2": errors.tolist(),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iq", type=Path)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("output", type=Path, help="New JSONL file")
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--symbol-rate", type=float, required=True)
    parser.add_argument("--tones", type=float, nargs="+", required=True)
    parser.add_argument("--block-size", type=int, default=65536)
    carrier = parser.add_mutually_exclusive_group()
    carrier.add_argument("--carrier-offset", type=float, default=0, help="Known offset in Hz")
    carrier.add_argument("--estimate-carrier-max-hz", type=float,
                         help="Estimate an unknown offset within the given absolute bound")
    parser.add_argument("--max-symbol-clock-ppm", type=float, default=0,
                        help="Fit a fixed symbol period within the given ppm bound")
    args = parser.parse_args()
    try:
        metadata = json.loads(args.sidecar.read_text())
        spans = decode(iq=args.iq, metadata=metadata, channel=args.channel,
                       symbol_rate=args.symbol_rate, tones=args.tones,
                       block_size=args.block_size, carrier_offset=args.carrier_offset,
                       max_carrier_offset=args.estimate_carrier_max_hz,
                       max_clock_ppm=args.max_symbol_clock_ppm)
        header = {"capture_metadata": metadata, "channel": args.channel,
                  "symbol_rate": args.symbol_rate, "tones_hz": args.tones}
        if args.max_symbol_clock_ppm:
            header["symbol_clock_bound_ppm"] = args.max_symbol_clock_ppm
        if args.estimate_carrier_max_hz is not None:
            header["carrier_search_max_hz"] = args.estimate_carrier_max_hz
        elif args.carrier_offset:
            header["carrier_offset_hz"] = args.carrier_offset
        with args.output.open("x") as output:
            output.write(json.dumps(header) + "\n")
            for span in spans:
                output.write(json.dumps(span) + "\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
