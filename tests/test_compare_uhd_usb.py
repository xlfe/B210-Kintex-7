import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from compare_uhd_usb import measure, parse_benchmark


def log(overrun, rate="56.000000"):
    return f"""[00:00:00.001000000] Testing receive rate {rate} Msps on 1 channels

Benchmark rate summary:
  Num received samples:     3359999984
  Num dropped samples:      {16 * overrun}
  Num overruns detected:    {overrun}
  Num transmitted samples:  0
  Num sequence errors (Tx): 0
  Num sequence errors (Rx): 0
  Num underruns detected:   0
  Num late commands:        0
  Num timeouts (Tx):        0
  Num timeouts (Rx):        0
"""


def test_cli_comparison_and_validation(tmp_path):
    pair = {"workload": "loaded"}
    for role, overrun, payload_rate in (("control", 1, 223000000), ("candidate", 0, 224000000)):
        metadata = {
            "device_serial": "bench", "fpga_sha256": "a"*64, "fx3_sha256": "b"*64,
            "host": "bench-linux", "usb_path": "controller-1/port-2", "rx_channels": [0],
            "requested_rate_hz": 56000000, "duration_seconds": 60, "rx_otw": "sc16",
            "rx_cpu": "sc16", "uhd_version": role, "uhd_executable_sha256": "c"*64,
            "exit_status": overrun,
            "clock_source": "internal", "master_clock_rate_hz": 56000000,
            "uhd_library_sha256": ("d" if role == "control" else "e") * 64,
        }
        usb = {"workload_intervals": [{
            "label": "loaded", "bracketed_by_endpoint_completions": True,
            "start_ns": 1000000000, "end_ns": 61000000000,
            "actual_success_bytes_per_second": payload_rate, "failed_completions": 0,
            "short_successful_transfers_with_known_request": 5, "uhd_overflow_events": overrun,
            "success_gap_ns": {"p50": 50000, "p99": 300000, "max": 500000},
        }]}
        pairs = {"metadata": f"{role}.json", "benchmark_log": f"{role}.log",
                 "usb_measurements": f"{role}-usb.json"}
        pair[role] = pairs
        (tmp_path / pairs["metadata"]).write_text(json.dumps(metadata))
        (tmp_path / pairs["benchmark_log"]).write_text(log(overrun))
        (tmp_path / pairs["usb_measurements"]).write_text(json.dumps(usb))
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"pairs": [pair]}))
    output = tmp_path / "results"
    subprocess.run([sys.executable, str(SCRIPTS / "compare_uhd_usb.py"), str(spec), str(output)], check=True)
    result = json.loads((output / "comparison.json").read_text())
    loaded = result["workloads"]["loaded"]
    assert loaded["candidate_minus_control_counters"]["overruns"] == -1
    assert loaded["candidate_minus_control_counters"]["dropped_samples"] == -16
    assert loaded["candidate_minus_control_usb_bytes_per_second"] == 1000000
    assert loaded["control"]["exit_status"] == 1
    assert len(result["inputs"]) == 7
    assert loaded["control"]["uhd_library_sha256"] == "d" * 64
    assert loaded["candidate"]["uhd_library_sha256"] == "e" * 64

    record = tmp_path / "candidate.json"
    metadata = json.loads(record.read_text())
    del metadata["uhd_library_sha256"]
    record.write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match="shared libuhd hashes"):
        measure(spec)
    metadata["uhd_library_sha256"] = "z" * 64
    record.write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match="uhd_library_sha256"):
        measure(spec)
    metadata["uhd_library_sha256"] = "e" * 64
    record.write_text(json.dumps(metadata))

    for key, value in (("clock_source", "external"), ("master_clock_rate_hz", 55000000)):
        record.write_text(json.dumps({**metadata, key: value}))
        with pytest.raises(ValueError, match=key):
            measure(spec)
    record.write_text(json.dumps(metadata))

    (tmp_path / "candidate.log").write_text(log(0, "55.000000"))
    with pytest.raises(ValueError, match="actual_rate_hz"):
        measure(spec)


def test_truncated_summary_fails():
    with pytest.raises(ValueError, match="Num timeouts"):
        parse_benchmark(log(0).rsplit("  Num timeouts", 1)[0])
