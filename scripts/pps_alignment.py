"""Measure PPS edge offsets from channels captured on a common timebase."""

import argparse
from bisect import bisect_left, bisect_right
import json
from pathlib import Path
from statistics import median

from offline_measure import fingerprint, save_json


def compare_utc_readback(entries, tick_rate, reference):
    if type(tick_rate) is not int or tick_rate <= 0 or not entries:
        raise ValueError("UTC readback requires observations and a positive integer device tick rate")
    reference = set(reference)
    observed = []
    previous_reference = previous_epoch = previous_offset = None
    for entry in entries:
        edge, epoch, device = (entry[key] for key in ("reference_ns", "utc_epoch_s", "device_time_ticks"))
        if any(type(value) is not int for value in (edge, epoch, device)) or edge not in reference:
            raise ValueError("UTC readback entries must name a recorded reference edge and integer times")
        if previous_reference is not None and (edge <= previous_reference or epoch <= previous_epoch):
            raise ValueError("UTC readback reference edges and epochs must be strictly increasing")
        offset = device - epoch * tick_rate
        observed.append({
            **entry,
            "device_minus_utc_ticks": offset,
            "offset_change_ticks": offset - previous_offset if previous_offset is not None else None,
        })
        previous_reference, previous_epoch, previous_offset = edge, epoch, offset
    return {"device_tick_rate_hz": tick_rate, "observations": observed}


def analyse(capture, window_ns):
    start, end = capture["start_ns"], capture["end_ns"]
    channels = capture["edges_ns"]
    reference_name = capture["reference"]
    if type(window_ns) is not int or window_ns < 0:
        raise ValueError("The matching window must be non-negative integer nanoseconds")
    if type(start) is not int or type(end) is not int or start < 0 or start >= end:
        raise ValueError("Supply increasing non-negative integer capture bounds")
    for edges in channels.values():
        if (any(type(edge) is not int or not start <= edge <= end for edge in edges)
                or any(a >= b for a, b in zip(edges, edges[1:]))):
            raise ValueError("Channel edges must be strictly increasing and inside the capture")
    reference = channels[reference_name]
    if any(b - a <= 2 * window_ns for a, b in zip(reference, reference[1:])):
        raise ValueError("Reference matching windows overlap")
    complete = [edge for edge in reference if start + window_ns <= edge <= end - window_ns]
    if not complete:
        raise ValueError("No reference edges with a complete matching window")

    results = {}
    for name, edges in channels.items():
        if name == reference_name:
            continue
        offsets = []
        missing = []
        ambiguous = []
        assigned = set()
        for edge in complete:
            first = bisect_left(edges, edge - window_ns)
            last = bisect_right(edges, edge + window_ns)
            matches = edges[first:last]
            assigned.update(matches)
            if len(matches) == 1:
                offsets.append({"reference_ns": edge, "offset_ns": matches[0] - edge})
            elif matches:
                ambiguous.append({"reference_ns": edge, "edges_ns": matches})
            else:
                missing.append(edge)
        values = [pair["offset_ns"] for pair in offsets]
        results[name] = {
            "matched": offsets, "missing_reference_ns": missing, "ambiguous": ambiguous,
            "outside_complete_windows_ns": [edge for edge in edges if edge not in assigned],
            "offset_min_ns": min(values) if values else None,
            "offset_median_ns": median(values) if values else None,
            "offset_max_ns": max(values) if values else None,
        }
    if not results:
        raise ValueError("Supply at least one channel alongside the reference")
    result = {
        "reference": reference_name, "window_ns": window_ns,
        "reference_edges_used": len(complete),
        "reference_edges_excluded_at_boundary": len(reference) - len(complete),
        "channels": results,
    }
    if "utc_readback" in capture:
        readback = capture["utc_readback"]
        result["utc_readback"] = compare_utc_readback(
            readback["observations"], readback["device_tick_rate_hz"], reference,
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("output", type=Path, help="new output directory")
    parser.add_argument("--window-ns", type=int, required=True, help="maximum absolute offset")
    args = parser.parse_args()
    result = analyse(json.loads(args.capture.read_text()), args.window_ns)
    args.output.mkdir()
    save_json(args.output / "measurements.json", result)
    save_json(args.output / "manifest.json", {
        "input": fingerprint(args.capture),
        "analysis_script": fingerprint(Path(__file__)),
    })


if __name__ == "__main__":
    main()
