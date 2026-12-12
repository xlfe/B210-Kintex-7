#!/usr/bin/env python3
"""Compare paired UHD benchmark and usbmon results under matched conditions."""

import argparse
from decimal import Decimal
import json
import math
from pathlib import Path
import re

from offline_measure import fingerprint, save_json


MATCH_SETTINGS = (
    "device_serial", "fpga_sha256", "fx3_sha256", "host", "usb_path",
    "rx_channels", "requested_rate_hz", "duration_seconds", "rx_otw", "rx_cpu",
)
OPTIONAL_MATCH_SETTINGS = ("clock_source", "master_clock_rate_hz")
COUNTERS = {
    "Num received samples": "received_samples",
    "Num dropped samples": "dropped_samples",
    "Num overruns detected": "overruns",
    "Num transmitted samples": "transmitted_samples",
    "Num sequence errors (Rx)": "rx_sequence_errors",
    "Num late commands": "late_commands",
    "Num timeouts (Rx)": "rx_timeouts",
}
USB_METRICS = (
    "actual_success_bytes_per_second", "failed_completions",
    "short_successful_transfers_with_known_request", "uhd_overflow_events",
)


def parse_benchmark(text):
    banner = re.findall(r"Testing receive rate (\d+(?:\.\d+)?) Msps on (\d+) channels?\b", text)
    if len(banner) != 1 or text.count("Benchmark rate summary:") != 1:
        raise ValueError("Expected one UHD receive benchmark and one complete summary")
    rate, channels = banner[0]
    summary = text.split("Benchmark rate summary:", 1)[1]
    counters = {}
    for label, key in COUNTERS.items():
        matches = re.findall(rf"(?m)^\s*{re.escape(label)}:\s*(\d+)\s*$", summary)
        if len(matches) != 1:
            raise ValueError(f"Missing or ambiguous benchmark counter: {label}")
        counters[key] = int(matches[0])
    if counters["transmitted_samples"]:
        raise ValueError("Comparison expects receive-only UHD benchmarks")
    return {
        "actual_rate_hz": float(Decimal(rate) * 1_000_000),
        "channel_count": int(channels), **counters,
    }


def measure(spec_path):
    spec = json.loads(spec_path.read_text())
    inputs = {spec_path: fingerprint(spec_path)}

    def read(relative):
        path = spec_path.parent / relative
        if path not in inputs:
            inputs[path] = fingerprint(path)
        return path.read_text()

    workloads = {}
    for pair in spec["pairs"]:
        label = pair["workload"]
        if not isinstance(label, str) or not label or label in workloads:
            raise ValueError("Workload names must be unique and nonempty")
        runs = {}
        for role in ("control", "candidate"):
            ref = pair[role]
            host = json.loads(read(ref["metadata"]))
            settings = {key: host[key] for key in MATCH_SETTINGS}
            settings.update({key: host.get(key) for key in OPTIONAL_MATCH_SETTINGS})
            for key in ("fpga_sha256", "fx3_sha256", "uhd_executable_sha256"):
                if not re.fullmatch(r"[0-9a-f]{64}", host[key]):
                    raise ValueError(f"Invalid SHA-256 in {key}")
            library_sha = host.get("uhd_library_sha256")
            if library_sha is not None and (
                not isinstance(library_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", library_sha)
            ):
                raise ValueError("Invalid SHA-256 in uhd_library_sha256")
            for key in ("duration_seconds", "requested_rate_hz"):
                if not math.isfinite(settings[key]) or settings[key] <= 0:
                    raise ValueError(f"Invalid acquisition setting: {key}")
            if type(host["exit_status"]) is not int or host["exit_status"] < 0:
                raise ValueError("Benchmark exit status must be a nonnegative integer")
            benchmark = parse_benchmark(read(ref["benchmark_log"]))
            if benchmark["channel_count"] != len(settings["rx_channels"]):
                raise ValueError("UHD readback channel count differs from the acquisition record")
            usb = json.loads(read(ref["usb_measurements"]))
            intervals = [item for item in usb["workload_intervals"] if item["label"] == label]
            if len(intervals) != 1 or not intervals[0]["bracketed_by_endpoint_completions"]:
                raise ValueError(f"{role} needs one bracketed USB interval for {label}")
            interval = intervals[0]
            duration = interval["end_ns"] - interval["start_ns"]
            byte_rate = interval["actual_success_bytes_per_second"]
            if duration <= 0 or byte_rate is None or not math.isfinite(byte_rate) or byte_rate < 0:
                raise ValueError(f"{role} has invalid USB interval duration or throughput for {label}")
            runs[role] = {
                "uhd_version": host["uhd_version"], "uhd_executable_sha256": host["uhd_executable_sha256"],
                "uhd_library_sha256": library_sha,
                "exit_status": host["exit_status"], "settings": settings, "benchmark": benchmark,
                "usb": {key: interval[key] for key in USB_METRICS},
                "successful_completion_gap_ns": interval["success_gap_ns"],
                "workload_duration_ns": duration,
            }

        control, candidate = runs["control"], runs["candidate"]
        if (control["uhd_library_sha256"] is None) != (candidate["uhd_library_sha256"] is None):
            raise ValueError(f"Supply shared libuhd hashes for both runs of {label}")
        differences = [
            key for key in (*MATCH_SETTINGS, *OPTIONAL_MATCH_SETTINGS)
            if control["settings"][key] != candidate["settings"][key]
        ]
        if control["benchmark"]["actual_rate_hz"] != candidate["benchmark"]["actual_rate_hz"]:
            differences.append("actual_rate_hz")
        if differences:
            raise ValueError(f"Bench conditions differ for {label}: {', '.join(differences)}")
        workloads[label] = {
            **runs,
            "candidate_minus_control_counters": {
                key: candidate["benchmark"][key] - control["benchmark"][key] for key in COUNTERS.values()
            },
            "candidate_minus_control_usb_bytes_per_second": (
                candidate["usb"]["actual_success_bytes_per_second"]
                - control["usb"]["actual_success_bytes_per_second"]
            ),
        }
    if not workloads:
        raise ValueError("Supply at least one workload pair")
    return {"workloads": workloads, "inputs": list(inputs.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path, help="New comparison directory")
    args = parser.parse_args()
    try:
        result = measure(args.spec)
        args.output.mkdir()
        save_json(args.output / "comparison.json", result)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
