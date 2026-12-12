#!/usr/bin/env python3
"""Identify supported signals in a saved single-signal IQ capture."""

import argparse
import json
from pathlib import Path

from b210_adsb import decode, extended_squitters
from fsk_sync import scan
from offline_measure import validate_capture_metadata


def identify(iq, metadata, channel, block_size=65536, *, fsk_sync=False,
             carrier_offset=0, max_carrier_offset=None):
    validate_capture_metadata(metadata)
    if not 0 <= channel < metadata["channels"]:
        raise ValueError("Channel index is outside the capture")
    if block_size < 1:
        raise ValueError("Block size must be positive")
    result = {
        "classification": "unknown",
        "channel": channel,
        "capture_metadata": metadata,
        "evidence": [],
    }
    if fsk_sync:
        evidence = scan(iq, metadata, channel, block_size, carrier_offset, max_carrier_offset)
        modes = {item["mode"] for item in evidence}
        result["evidence"] = evidence
        if len(modes) == 1:
            result.update(classification=next(iter(modes)), reason="exact-sync-pattern")
        else:
            result["reason"] = "multiple-sync-families" if modes else "no-verified-protocol-evidence"
        return result

    chips = metadata["sample_rate_hz"] / 2_000_000
    if chips < 2 or not chips.is_integer():
        result["reason"] = "unsupported-mode-s-sample-rate"
        return result

    candidates = decode(iq, metadata, channel, block_size, min_ratio=2)
    evidence = [
        {
            "downlink_format": frame["downlink_format"],
            "first_input_sample_index": frame["first_input_sample_index"],
            "frame_hex": frame["frame_hex"],
        }
        for frame in extended_squitters(candidates)
    ]
    if evidence:
        result.update(classification="mode-s-extended-squitter",
                      reason="valid-direct-parity", evidence=evidence)
    else:
        result["reason"] = "no-verified-protocol-evidence"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iq", type=Path)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("output", type=Path, help="New JSON report")
    parser.add_argument("--channel", type=int, default=0)
    parser.add_argument("--fsk-sync", action="store_true", help="Scan narrowband IQ for DMR, P25 and NXDN sync")
    carrier = parser.add_mutually_exclusive_group()
    carrier.add_argument("--carrier-offset", type=float, default=0, help="Known FSK carrier offset in Hz")
    carrier.add_argument("--estimate-carrier-max-hz", type=float,
                         help="Estimate an unknown FSK offset within the given absolute bound")
    args = parser.parse_args()
    if (args.carrier_offset or args.estimate_carrier_max_hz is not None) and not args.fsk_sync:
        parser.error("FSK carrier options require --fsk-sync")
    try:
        result = identify(args.iq, json.loads(args.sidecar.read_text()), args.channel,
                          fsk_sync=args.fsk_sync, carrier_offset=args.carrier_offset,
                          max_carrier_offset=args.estimate_carrier_max_hz)
        with args.output.open("x") as output:
            output.write(json.dumps(result, indent=2) + "\n")
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
