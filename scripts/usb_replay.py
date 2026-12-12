"""Measure Linux USB bulk-IN completion timing from a saved usbmon capture."""

import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import subprocess

import numpy as np

from offline_measure import fingerprint, save_json

FIELDS = ("frame.time_epoch", "usb.urb_id", "usb.urb_type", "usb.urb_status", "usb.urb_len")


def tshark_arguments(capture, bus, device, endpoint):
    display = (
        f"usb.bus_id == {bus} && usb.device_address == {device} && "
        f"usb.endpoint_address == 0x{endpoint:02x} && usb.transfer_type == 0x03"
    )
    command = ["tshark", "-n", "-r", str(capture), "-Y", display, "-T", "fields", "-E", "occurrence=f"]
    for field in FIELDS:
        command.extend(("-e", field))
    return command


def extract_completions(rows):
    pending = {}
    completions = []
    submission_count = 0
    peak_outstanding = 0
    previous_time = -1
    for time_epoch, urb_id, kind, status, length in rows:
        timestamp = int(Decimal(time_epoch) * 1_000_000_000)
        if timestamp < previous_time:
            raise ValueError("Selected USB records are out of timestamp order")
        previous_time = timestamp
        kind = kind.strip("'")
        status, length = int(status), int(length)
        if kind == "S":
            if urb_id in pending:
                raise ValueError(f"Repeated submission before completion: {urb_id}")
            pending[urb_id] = (timestamp, length)
            submission_count += 1
            peak_outstanding = max(peak_outstanding, len(pending))
        elif kind in ("C", "E"):
            submission = pending.pop(urb_id, None)
            completions.append({
                "t_ns": timestamp, "urb_id": urb_id, "status": status,
                "success": kind == "C" and status == 0,
                "actual_bytes": length if kind == "C" and status == 0 else None,
                "requested_bytes": submission[1] if submission else None,
                "submit_to_completion_ns": timestamp - submission[0] if submission else None,
            })
    return completions, {
        "submissions": submission_count,
        "peak_observed_outstanding": peak_outstanding,
        "submissions_without_completion": len(pending),
        "completions_without_submission": sum(row["requested_bytes"] is None for row in completions),
    }


def completion_summary(completions):
    successful = [item for item in completions if item["success"]]
    times = [item["t_ns"] for item in successful]
    gaps = np.diff(times) if times else []
    short_count = sum(
        item["requested_bytes"] is not None and item["actual_bytes"] < item["requested_bytes"]
        for item in successful
    )
    return {
        "successful_completions": len(successful),
        "failed_completions": len(completions) - len(successful),
        "actual_success_bytes": sum(item["actual_bytes"] for item in successful),
        "short_successful_transfers_with_known_request": short_count,
        "success_completion_span_ns": times[-1] - times[0] if times else None,
        "success_gap_ns": {
            "p50": float(np.percentile(gaps, 50)),
            "p99": float(np.percentile(gaps, 99)),
            "max": int(max(gaps)),
        } if len(gaps) else None,
    }


def load_host_events(path):
    events = [] if path is None else [
        json.loads(line) for line in path.read_text().splitlines() if line.strip()
    ]
    for event in events:
        if type(event["t_ns"]) is not int or event["t_ns"] < 0:
            raise ValueError("Host events need non-negative integer epoch nanoseconds")
        if event["kind"] == "workload":
            if not isinstance(event.get("label"), str):
                raise ValueError("Workload event needs a label")
        elif event["kind"] != "uhd_overflow":
            raise ValueError(f"Unknown host event kind: {event['kind']}")
    return sorted(events, key=lambda event: event["t_ns"])


def workload_summary(completions, host_events):
    markers = [event for event in host_events if event["kind"] == "workload"]
    results = []
    for marker, following in zip(markers, markers[1:]):
        start, end = marker["t_ns"], following["t_ns"]
        if start == end:
            raise ValueError("Workload markers must have distinct timestamps")
        selected = [item for item in completions if start <= item["t_ns"] < end]
        metrics = completion_summary(selected)
        covered = completions[0]["t_ns"] <= start and end <= completions[-1]["t_ns"]
        results.append({
            "label": marker["label"], "start_ns": start, "end_ns": end,
            "bracketed_by_endpoint_completions": covered,
            "actual_success_bytes_per_second": (
                metrics["actual_success_bytes"] * 1_000_000_000 / (end - start) if covered else None
            ),
            "uhd_overflow_events": sum(
                event["kind"] == "uhd_overflow" and start <= event["t_ns"] < end
                for event in host_events
            ),
            **metrics,
        })
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--bus", type=int, required=True)
    parser.add_argument("--device", type=int, required=True)
    parser.add_argument("--endpoint", type=lambda text: int(text, 0), required=True)
    parser.add_argument("--host-events", type=Path, help="JSONL with epoch-nanosecond host events")
    args = parser.parse_args()
    if not 0x81 <= args.endpoint <= 0x8f:
        parser.error("--endpoint must identify a non-control USB IN endpoint")
    args.output.mkdir()
    command = tshark_arguments(args.capture, args.bus, args.device, args.endpoint)
    with (args.output / "tshark.tsv").open("w") as rows:
        subprocess.run(command, stdout=rows, check=True)
    with (args.output / "tshark.tsv").open() as rows:
        completions, coverage = extract_completions(csv.reader(rows, delimiter="\t"))
    if not completions:
        parser.error("No matching bulk-IN completions in the capture")
    host_events = load_host_events(args.host_events)
    save_json(args.output / "measurements.json", {
        **completion_summary(completions), **coverage,
        "host_events": host_events,
        "workload_intervals": workload_summary(completions, host_events),
        "uhd_overflow_events": (
            sum(event["kind"] == "uhd_overflow" for event in host_events)
            if args.host_events is not None else None
        ),
        "completions": completions,
    })
    save_json(args.output / "manifest.json", {
        "evidence": "Offline Linux usbmon replay. Completion gaps do not establish sample loss.",
        "inputs": [fingerprint(args.capture)] + (
            [fingerprint(args.host_events)] if args.host_events else []
        ),
        "analysis_script": fingerprint(Path(__file__)),
        "tshark": subprocess.check_output(["tshark", "--version"], text=True).splitlines()[0],
        "command": command,
    })


if __name__ == "__main__":
    main()
