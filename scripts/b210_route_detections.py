#!/usr/bin/env python3
"""Associate S1 tracks with RF and protocol evidence in an overlapping IQ capture."""

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve, firwin

from b210_adsb import detect, extended_squitters
from b210_dpsk import capture_spans
from fsk_sync import scan
from offline_measure import capture_blocks, fingerprint, validate_capture_metadata
from spectrum_transport import BINS


MODE_S_HZ = 1090_000_000
FILTER_HZ = 1_500_000
TICK_MODULUS = 2**64


def tick_delta(tick, anchor):
    return (tick - anchor + TICK_MODULUS // 2) % TICK_MODULUS - TICK_MODULUS // 2


def resolve_anchor(detections, metadata, anchor_tick, sample_index):
    if anchor_tick is not None and sample_index is not None:
        return anchor_tick, sample_index
    if anchor_tick is not None or sample_index is not None:
        raise ValueError("Supply both explicit anchor fields or neither")
    capture_id = metadata.get("joint_capture_id")
    if (not capture_id or capture_id != detections.get("joint_capture_id")
            or metadata.get("tick_domain") != "radio-0-vita-time"
            or detections.get("tick_domain") != metadata["tick_domain"]
            or metadata.get("master_clock_rate_hz") != detections["sample_rate_hz"]
            or "first_radio_tick" not in metadata):
        raise ValueError("Automatic anchor requires matching joint radio-0 capture metadata")
    return metadata["first_radio_tick"], 0


def route(detections, iq, metadata, channel, anchor_tick, sample_index, *, fsk_sync=False,
          carrier_offset=0, max_carrier_offset=None):
    validate_capture_metadata(metadata)
    if metadata["discontinuities"] or metadata.get("overflow_events") or metadata.get("capture_errors"):
        raise ValueError("Replay needs contiguous IQ with a single verified timing anchor")
    if not 0 <= channel < metadata["channels"]:
        raise ValueError("Channel index is outside the capture")
    if not 0 <= sample_index < metadata["sample_count"] or not 0 <= anchor_tick < TICK_MODULUS:
        raise ValueError("Timing anchor is outside the capture")
    rate = metadata["sample_rate_hz"]
    clock = detections["sample_rate_hz"]
    if not math.isfinite(clock) or clock <= 0:
        raise ValueError("S1 tick rate must be finite and positive")
    s1_lo = detections["rf_lo_hz"]
    iq_lo = metadata["centre_frequency_hz"]
    if not math.isfinite(s1_lo) or not math.isfinite(iq_lo):
        raise ValueError("Both captures need a finite RF centre")
    rate_ratio = Fraction(str(clock)) / Fraction(str(rate))
    half_chip = rate / 2_000_000
    offset = MODE_S_HZ - iq_lo
    if fsk_sync:
        available = rate >= 9600
        centre = iq_lo + carrier_offset
        margin = max_carrier_offset or 0
    else:
        available = half_chip >= 2 and half_chip.is_integer() and abs(offset) + FILTER_HZ < rate / 2
        centre, margin = MODE_S_HZ, 0
    tracks = {}
    bin_width = clock / BINS
    for frame in detections["frames"]:
        if frame["flags"]:
            continue
        for signal in frame["signals"]:
            start = tick_delta(signal["frame_tick"], anchor_tick)
            stop = start + signal["frame_ticks"]
            low = s1_lo + (signal["low_bin"] - BINS / 2 - 0.5) * bin_width
            high = s1_lo + (signal["high_bin"] - BINS / 2 - 0.5) * bin_width
            track = tracks.setdefault(signal["track"], {"intervals": [], "evidence": [], "ambiguous_hits": 0})
            if low <= centre + margin and centre - margin < high:
                track["intervals"].append((start, stop, low, high))

    if available and any(track["intervals"] for track in tracks.values()):
        if fsk_sync:
            candidates = scan(iq, metadata, channel, 65536, carrier_offset, max_carrier_offset)
        else:
            [(_, values)] = capture_spans(capture_blocks(iq, metadata, channel, 65536), [])
            mixed = values * np.exp(-2j * np.pi * offset / rate * np.arange(values.size))
            filtered = fftconvolve(mixed, firwin(129, FILTER_HZ, fs=rate), mode="same")
            pulses = (
                {"first_input_sample_index": index, "ppm_power_differences": soft}
                for index, _, soft in detect(filtered, int(half_chip), 2)
            )
            candidates = [
                {key: frame[key] for key in ("first_input_sample_index", "frame_hex", "downlink_format")}
                for frame in extended_squitters(pulses)
            ]
        for candidate in candidates:
            position = candidate["first_input_sample_index"]
            delta = (Fraction(str(position)) - sample_index) * rate_ratio
            rf = iq_lo + candidate["carrier_offset_hz"] if fsk_sync else MODE_S_HZ
            matches = [
                track for track in tracks.values()
                if any(start <= delta < stop and low <= rf < high
                       for start, stop, low, high in track["intervals"])
            ]
            if len(matches) == 1:
                matches[0]["evidence"].append(candidate)
            elif len(matches) > 1:
                for track in matches:
                    track["ambiguous_hits"] += 1

    def classification(track):
        if not fsk_sync:
            return "mode-s-extended-squitter" if track["evidence"] else "unknown"
        modes = {item["mode"] for item in track["evidence"]}
        return next(iter(modes)) if len(modes) == 1 else "unknown"

    prefix = "fsk" if fsk_sync else "mode_s"
    return [
        {
            "track": track_id,
            "classification": classification(track),
            f"{prefix}_rf_match": bool(track["intervals"]),
            f"{prefix}_input_available": available,
            "evidence": track["evidence"],
            "ambiguous_hits": track["ambiguous_hits"],
        }
        for track_id, track in sorted(tracks.items())
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detections", type=Path, help="S1 offline replay JSON")
    parser.add_argument("iq", type=Path)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("output", type=Path, help="New identification JSON")
    parser.add_argument("--anchor-tick", type=int)
    parser.add_argument("--anchor-sample", type=int)
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--fsk-sync", action="store_true",
                        help="Use C2c IQ for narrowband sync recognition")
    carrier = parser.add_mutually_exclusive_group()
    carrier.add_argument("--carrier-offset", type=float, default=0, help="Known FSK carrier offset in Hz")
    carrier.add_argument("--estimate-carrier-max-hz", type=float,
                         help="Estimate an unknown FSK offset within the given absolute bound")
    args = parser.parse_args()
    if (args.carrier_offset or args.estimate_carrier_max_hz is not None) and not args.fsk_sync:
        parser.error("FSK carrier options require --fsk-sync")
    if not math.isfinite(args.carrier_offset):
        parser.error("Carrier offset must be finite")
    if args.estimate_carrier_max_hz is not None and (
            not math.isfinite(args.estimate_carrier_max_hz) or args.estimate_carrier_max_hz <= 0):
        parser.error("Carrier search bound must be finite and positive")
    try:
        detections = json.loads(args.detections.read_text())
        metadata = json.loads(args.sidecar.read_text())
        anchor, sample = resolve_anchor(detections, metadata, args.anchor_tick, args.anchor_sample)
        result = route(detections, args.iq, metadata, args.channel, anchor, sample,
                       fsk_sync=args.fsk_sync, carrier_offset=args.carrier_offset,
                       max_carrier_offset=args.estimate_carrier_max_hz)
        report = {
            "anchor_tick": anchor, "anchor_iq_sample": sample,
            "channel": args.channel, "tracks": result,
            "inputs": [fingerprint(path) for path in (args.detections, args.iq, args.sidecar)],
        }
        with args.output.open("x") as output:
            output.write(json.dumps(report, indent=2) + "\n")
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
