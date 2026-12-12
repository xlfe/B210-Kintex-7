#!/usr/bin/env python3
"""Replay the same offline IQ through this receiver and the pinned Nuand C decoder."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np

from b210_adsb import decode, extended_squitters
from offline_measure import capture_blocks, fingerprint, save_json, validate_capture_metadata


NATIVE_RATE = 16_000_000
PREPAD = 256
POSTPAD = 4096


def compare(iq, sidecar, nuand, output, compiler):
    if sys.byteorder != "little":
        raise ValueError("Nuand replay requires a little-endian host")
    metadata = json.loads(sidecar.read_text())
    validate_capture_metadata(metadata)
    input_identity = fingerprint(iq)
    if metadata.get("iq_sha256", input_identity["sha256"]) != input_identity["sha256"]:
        raise ValueError("Input IQ does not match its sidecar hash")
    if (metadata["channels"] != 1 or metadata["discontinuities"] or metadata.get("overflow_events")
            or metadata.get("capture_errors")):
        raise ValueError("Comparison requires one contiguous IQ channel")
    rate = metadata["sample_rate_hz"]
    if rate not in (8_000_000, NATIVE_RATE):
        raise ValueError("Comparison accepts 8 or 16 MS/s IQ")

    source = Path(__file__).resolve()
    repo = source.parents[1]
    gitlink = subprocess.check_output(
        ["git", "-C", str(repo), "ls-tree", "HEAD", "upstream/bladeRF-adsb"], text=True,
    ).split()
    commit = subprocess.check_output(
        ["git", "-C", str(nuand), "rev-parse", "HEAD"], text=True,
    ).strip()
    if len(gitlink) < 3 or gitlink[0] != "160000" or commit != gitlink[2]:
        raise ValueError("Nuand checkout must match the project bladeRF-adsb gitlink")
    files = [nuand / "c" / name for name in ("adsb.c", "adsb.h", "cnutil.c", "cnutil.h")]
    adapter = source.with_name("nuand_adsb_replay.c")
    source_hashes = [fingerprint(path) for path in (source, adapter, *files)]

    values = np.concatenate([block for _, block in capture_blocks(iq, metadata, 0, 65536)])
    ratio = int(NATIVE_RATE / rate)
    samples = np.pad(np.repeat(values, ratio), (PREPAD, POSTPAD))
    components = np.column_stack((samples.real, samples.imag))
    if np.max(abs(components)) > 1:
        raise ValueError("IQ exceeds the declared full scale")
    # Use the same SC16 words in both decoders. Nuand expects Q11 samples.
    quantised = np.rint(components * 2048).clip(-2048, 2047).astype("<i2")
    output.mkdir()
    replay = output / "replay.iq"
    quantised.tofile(replay)
    replay_identity = fingerprint(replay)
    truth = dict(metadata.get("truth", {}))
    if "first_preamble_sample_index" in truth:
        truth["first_preamble_sample_index"] = PREPAD + ratio * truth["first_preamble_sample_index"]
    replay_meta = {
        **metadata, "format": "sc16", "iq_order": "IQ", "byte_order": "little",
        "full_scale": 2048, "sample_rate_hz": NATIVE_RATE, "sample_count": len(samples),
        "iq_sha256": replay_identity["sha256"], "truth": truth,
    }
    save_json(output / "replay.json", replay_meta)
    ours = Counter(frame["frame_hex"] for frame in extended_squitters(
        decode(replay, replay_meta, 0, 65536, 2)))
    with TemporaryDirectory() as scratch:
        executable = Path(scratch) / "nuand-replay"
        build = subprocess.run(
            [compiler, "-O2", "-I", str(nuand / "c"), str(adapter),
             str(files[0]), str(files[2]), "-o", str(executable)],
            check=True, text=True, capture_output=True,
        )
        (output / "compile.log").write_text(build.stderr)
        with replay.open("rb") as incoming:
            stdout = subprocess.check_output([str(executable)], stdin=incoming, text=True)
    (output / "nuand.txt").write_text(stdout)
    theirs = Counter(
        line for line in stdout.splitlines()
        if re.fullmatch(r"[0-9A-F]{28}", line) and int(line[:2], 16) >> 3 in (17, 18)
    )
    expected = metadata.get("truth", {}).get("frame_hex")
    sets_match = ours.keys() == theirs.keys()
    truth_matches = expected is None or ours.keys() == {expected}
    report = {
        "unique_frames_match": sets_match, "fixture_truth_matches": truth_matches,
        "expected_frame": expected, "project_frames": dict(ours), "nuand_frames": dict(theirs),
        "nuand_commit": commit, "compiler": subprocess.check_output([compiler, "--version"], text=True).splitlines()[0],
        "resampling": "repeat" if ratio > 1 else "none",
        "zero_padding_samples": [PREPAD, POSTPAD],
        "inputs": [input_identity, fingerprint(sidecar), replay_identity],
        "source_files": source_hashes,
    }
    save_json(output / "comparison.json", report)
    return sets_match and truth_matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iq", type=Path)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--nuand", type=Path, required=True)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    try:
        return 0 if compare(args.iq, args.sidecar, args.nuand, args.output, args.cc) else 1
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            print(exc.stderr, file=sys.stderr, end="")
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
