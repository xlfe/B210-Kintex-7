#!/usr/bin/env python3
"""Score receiver 4-FSK symbol files against a known bench vector."""

import argparse
import json
import math
from pathlib import Path

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from offline_measure import fingerprint, save_json


def symbols(values):
    labels = np.asarray(values)
    if labels.ndim != 1 or labels.dtype.kind not in "iu" or np.any((labels < 0) | (labels > 3)):
        raise ValueError("Expected a sequence of integer 4-FSK tone indices")
    return labels


def score(path, truth, reference, prefix_size, max_errors, bit_mapping):
    with path.open() as source:
        header = json.loads(next(source, "{}"))
        if header.get("symbol_rate") != truth["symbol_rate"] or header.get("tones_hz") != truth["tones_hz"]:
            raise ValueError(f"Symbol rate or tone alphabet differs from the fixture: {path}")
        candidates = []
        for line in source:
            span = json.loads(line)
            observed = symbols(span["symbol_indices"])
            if observed.size < prefix_size:
                continue
            windows = sliding_window_view(observed, prefix_size)
            errors = np.count_nonzero(windows != reference[:prefix_size], axis=1)
            for start in np.flatnonzero(errors <= max_errors):
                candidates.append((int(errors[start]), span, observed, int(start)))
    if not candidates:
        return {"status": "missed"}
    best = min(entry[0] for entry in candidates)
    matches = [entry for entry in candidates if entry[0] == best]
    if len(matches) != 1:
        return {"status": "ambiguous", "prefix_errors": best}
    _, span, observed, start = matches[0]
    if start + reference.size > observed.size:
        return {"status": "truncated", "prefix_errors": best}
    actual = observed[start + prefix_size:start + reference.size]
    expected = reference[prefix_size:]
    differences = bit_mapping[actual] ^ bit_mapping[expected]
    bit_errors = np.count_nonzero(differences & 1) + np.count_nonzero(differences & 2)
    return {
        "status": "scored", "prefix_errors": best,
        "first_input_sample_index": span["first_input_sample_index"] + start * span["samples_per_symbol"],
        "payload_symbols": int(expected.size),
        "symbol_errors": int(np.count_nonzero(actual != expected)),
        "payload_bits": int(2 * expected.size), "bit_errors": int(bit_errors),
    }


def measure(spec_path):
    spec = json.loads(spec_path.read_text())
    fixture_path = spec_path.parent / spec["fixture"]
    fixture = json.loads(fixture_path.read_text())
    if fixture["mode"] != "4fsk":
        raise ValueError("This scorer requires a T2 4-FSK fixture")
    truth = fixture["truth"]
    reference = symbols(truth["symbol_indices"])
    prefix_size, max_errors = spec["prefix_symbols"], spec["max_prefix_errors"]
    if (type(prefix_size) is not int or type(max_errors) is not int
            or not 0 <= max_errors < prefix_size < reference.size):
        raise ValueError("Prefix and error budget must leave a nonempty payload")
    mapping = symbols(spec["tone_bit_mapping"])
    if sorted(mapping) != [0, 1, 2, 3]:
        raise ValueError("Map each tone index to a distinct two-bit value")
    points = {}
    input_hashes = [fingerprint(spec_path), fingerprint(fixture_path)]
    seen = set()
    for trial in spec["trials"]:
        level = trial["input_dbm"]
        if not math.isfinite(level):
            raise ValueError("Input level must be finite")
        path = (spec_path.parent / trial["symbols"]).resolve()
        if path in seen:
            raise ValueError(f"Duplicate trial: {path}")
        seen.add(path)
        input_hashes.append(fingerprint(path))
        result = score(path, truth, reference, prefix_size, max_errors, mapping)
        points.setdefault(level, []).append({"symbols": str(path), **result})
    if not points:
        raise ValueError("Provide at least one receiver trial")

    levels = []
    for level, trials in sorted(points.items()):
        scored = [trial for trial in trials if trial["status"] == "scored"]
        bits = sum(t["payload_bits"] for t in scored)
        errors = sum(t["bit_errors"] for t in scored)
        levels.append({
            "input_dbm": level, "trial_count": len(trials),
            "scored_bursts": len(scored), "unscored_bursts": len(trials) - len(scored),
            "scored_payload_bits": bits, "payload_bit_errors": errors,
            "conditional_ber": errors / bits if bits else None,
            "trials": trials,
        })
    return {"levels": levels, "prefix_symbols": prefix_size, "max_prefix_errors": max_errors,
            "tone_bit_mapping": mapping.tolist(), "inputs": input_hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path, help="New result directory")
    args = parser.parse_args()
    try:
        result = measure(args.spec)
        args.output.mkdir()
        save_json(args.output / "receiver-errors.json", result)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
