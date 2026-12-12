#!/usr/bin/env python3
"""Convert a C2c IQ capture into one decoder WAV per uninterrupted span."""

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path

import numpy as np
from scipy.io.wavfile import write
from scipy.signal import resample_poly

from offline_measure import capture_blocks, fingerprint, validate_capture_metadata


def discriminator_spans(blocks, discontinuities, rate):
    """Yield the index of the first phase pair's second sample and its span."""
    boundaries = set(discontinuities)
    previous = 0j
    pieces = []
    start = None
    scale = rate / (2 * np.pi)
    for offset, values in blocks:
        if offset in boundaries:
            if pieces:
                yield start, np.concatenate(pieces)
                pieces.clear()
            previous = 0j

        valid = values != 0
        delayed = np.r_[previous, values[:-1]]
        paired = valid & (delayed != 0)
        indices = np.flatnonzero(paired)
        for run in np.split(indices, np.flatnonzero(np.diff(indices) != 1) + 1):
            if not run.size:
                continue
            if run[0] or not pieces:
                if pieces:
                    yield start, np.concatenate(pieces)
                    pieces.clear()
                start = offset + int(run[0])
            pieces.append(np.angle(values[run] * delayed[run].conj()) * scale)
        if pieces and not valid[-1]:
            yield start, np.concatenate(pieces)
            pieces.clear()
        previous = values[-1]
    if pieces:
        yield start, np.concatenate(pieces)


def convert(iq, metadata, output, channel, audio_rate, deviation, block_size, *, carrier_offset=0):
    validate_capture_metadata(metadata)
    input_rate = metadata["sample_rate_hz"]
    if not 0 < audio_rate <= input_rate or block_size < 1:
        raise ValueError("Require a positive block size and WAV rate at or below the IQ rate")
    if not 0 < deviation < input_rate / 2:
        raise ValueError("Full-scale deviation must be positive and below IQ Nyquist")
    if not math.isfinite(carrier_offset) or abs(carrier_offset) + deviation >= input_rate / 2:
        raise ValueError("Carrier offset and deviation must fit within IQ Nyquist")
    ratio = Fraction(audio_rate) / Fraction(str(input_rate))
    if max(ratio.numerator, ratio.denominator) > 100_000:
        raise ValueError("IQ and WAV rates need a smaller exact resampling ratio")

    input_identity = fingerprint(iq)
    if "iq_sha256" in metadata and metadata["iq_sha256"] != input_identity["sha256"]:
        raise ValueError("Input IQ does not match its capture SHA-256")

    output.mkdir()
    manifest = {
        "input_iq": input_identity,
        "channel": channel,
        "input_sample_rate_hz": input_rate,
        "audio_sample_rate_hz": audio_rate,
        "full_scale_deviation_hz": deviation,
        "carrier_offset_correction_hz": carrier_offset,
        "capture_metadata": metadata,
        "spans": [],
    }
    blocks = capture_blocks(iq, metadata, channel, block_size)
    spans = discriminator_spans(blocks, metadata["discontinuities"], input_rate)
    for index, (start, frequency) in enumerate(spans):
        audio = resample_poly(frequency - carrier_offset, ratio.numerator, ratio.denominator)
        pcm = np.rint(audio * (32768 / deviation))
        filename = f"fm-{index:04d}.wav"
        wav_path = output / filename
        write(wav_path, audio_rate, pcm.clip(-32768, 32767).astype(np.int16))
        manifest["spans"].append({
            "file": filename,
            "sha256": fingerprint(wav_path)["sha256"],
            "first_input_sample_index": start,
            "discriminator_samples": frequency.size,
            "audio_samples": audio.size,
            "clipped_audio_samples": int(np.count_nonzero((pcm < -32768) | (pcm > 32767))),
        })
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iq", type=Path)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("output", type=Path, help="New directory for the WAV files and manifest")
    parser.add_argument("--channel", type=int, default=0, help="Channel index in the IQ file")
    parser.add_argument("--audio-rate", type=int, default=48000)
    parser.add_argument("--deviation", type=float, required=True, help="Full-scale deviation in Hz")
    parser.add_argument("--carrier-offset", type=float, default=0, help="known residual carrier offset in Hz")
    parser.add_argument("--block-size", type=int, default=65536)
    args = parser.parse_args()
    try:
        convert(args.iq, json.loads(args.sidecar.read_text()), args.output,
                args.channel, args.audio_rate, args.deviation, args.block_size,
                carrier_offset=args.carrier_offset)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
