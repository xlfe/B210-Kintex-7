import json
from pathlib import Path
import struct
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def make_usbmon_capture(path):
    # PCAP LINKTYPE_USB_LINUX_MMAPPED, 64-byte usbmon headers.
    events = [
        (0, 1, "S", -115, 512, 5),
        (10, 2, "S", -115, 512, 5),
        (20, 1, "C", 0, 400, 5),
        (30, 2, "C", -32, 0, 5),
        (60, 3, "C", 0, 512, 5),
        (70, 4, "S", -115, 512, 5),
        (80, 9, "C", 0, 4096, 6),
    ]
    with path.open("wb") as stream:
        stream.write(struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 220))
        for micros, urb, event, status, length, device in events:
            header = struct.pack(
                "<QBBBBHBBqiiII8siiII", urb, ord(event), 3, 0x86, device, 1,
                45, 45, 100, micros, status, length, 0, bytes(8), 0, 0, 0, 0,
            )
            stream.write(struct.pack("<IIII", 100, micros, len(header), len(header)) + header)


def test_tshark_linux_usbmon_replay(tmp_path):
    capture = tmp_path / "test.pcap"
    make_usbmon_capture(capture)
    events = tmp_path / "host.jsonl"
    events.write_text(
        '{"t_ns":100000000000,"kind":"workload","label":"idle"}\n'
        '{"t_ns":100000020000,"kind":"workload","label":"steady"}\n'
        '{"t_ns":100000030000,"kind":"uhd_overflow"}\n'
        '{"t_ns":100000040000,"kind":"workload","label":"loaded"}\n'
        '{"t_ns":100000060000,"kind":"workload","label":"end"}\n'
    )
    out = tmp_path / "results"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/usb_replay.py"), str(capture), str(out),
         "--bus", "1", "--device", "5", "--endpoint", "0x86", "--host-events", str(events)],
        check=True,
    )
    result = json.loads((out / "measurements.json").read_text())
    assert result["actual_success_bytes"] == 912
    assert result["success_gap_ns"] == {"p50": 40000.0, "p99": 40000.0, "max": 40000}
    assert result["failed_completions"] == 1
    assert result["short_successful_transfers_with_known_request"] == 1
    assert result["completions_without_submission"] == 1
    assert result["submissions_without_completion"] == 1
    assert result["peak_observed_outstanding"] == 2
    assert result["uhd_overflow_events"] == 1
    assert result["completions"][0]["submit_to_completion_ns"] == 20000
    idle, steady, loaded = result["workload_intervals"]
    assert idle["actual_success_bytes_per_second"] is None
    assert steady["actual_success_bytes_per_second"] == 20_000_000
    assert steady["uhd_overflow_events"] == 1
    assert steady["failed_completions"] == 1
    assert loaded["actual_success_bytes_per_second"] == 0
    assert loaded["success_gap_ns"] is None
