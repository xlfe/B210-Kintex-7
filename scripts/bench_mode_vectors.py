#!/usr/bin/env python3
"""Write deterministic offline IQ vectors for the S2 front ends."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


MODES = ("fm", "4fsk", "pi4-dqpsk", "mode-s")
MODE_S_FRAME = "8D40621D58C382D690C8AC2863A7"


def waveform(mode, rng):
    if mode not in MODES:
        raise ValueError(f"Unsupported vector mode: {mode}")
    if mode == "fm":
        rate, deviation, tone = 96000, 2500, 1000
        frequency = deviation * np.sin(2 * np.pi * tone * np.arange(9600) / rate)
        iq = np.exp(2j * np.pi * np.cumsum(frequency) / rate)
        return rate, iq, {"tone_hz": tone, "peak_deviation_hz": deviation}

    if mode == "mode-s":
        rate, half_chip = 8000000, 4
        bits = np.unpackbits(np.frombuffer(bytes.fromhex(MODE_S_FRAME), dtype=np.uint8))
        preamble = [1, 0, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0]
        ppm = np.column_stack((bits, 1 - bits)).ravel()
        iq = np.r_[np.zeros(23), np.repeat(np.r_[preamble, ppm], half_chip)]
        return rate, iq, {"first_preamble_sample_index": 23, "frame_hex": MODE_S_FRAME}

    rate, period, lead = 48000, 10, 7
    labels = rng.integers(4, size=256)
    truth = {"symbol_rate": rate // period, "symbol_indices": labels.tolist()}
    if mode == "4fsk":
        tones = np.array([-4500, -1500, 1500, 4500])
        frequency = np.r_[np.full(lead, tones[0]), np.repeat(tones[labels], period)]
        iq = np.exp(2j * np.pi * np.cumsum(frequency) / rate)
        truth.update(tones_hz=tones.tolist(), first_symbol_sample_index=lead)
    else:
        steps = np.array([45, 135, -135, -45])
        phase = np.r_[0, np.cumsum(np.deg2rad(steps[labels]))]
        iq = np.r_[np.zeros(lead), np.repeat(np.exp(1j * phase), period)]
        truth.update(phase_steps_degrees=steps.tolist(), first_symbol_sample_index=lead + period)
    return rate, iq, truth


def write_vector(output, mode, seed):
    rate, iq, truth = waveform(mode, np.random.default_rng(seed))
    data = np.column_stack((iq.real, iq.imag)).astype("<f4").tobytes()
    metadata = {
        "origin": "synthetic", "generator": "bench_mode_vectors/v1", "seed": seed,
        "mode": mode, "sample_rate_hz": rate, "sample_count": len(iq), "channels": 1,
        "format": "cf32", "byte_order": "little", "iq_order": "IQ", "full_scale": 1,
        "discontinuities": [], "iq_sha256": hashlib.sha256(data).hexdigest(), "truth": truth,
    }
    output.mkdir()
    (output / "capture.iq").write_bytes(data)
    (output / "capture.json").write_text(json.dumps(metadata, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("output", type=Path, help="New vector directory")
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args()
    try:
        write_vector(args.output, args.mode, args.seed)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
