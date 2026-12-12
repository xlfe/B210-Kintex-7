from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from telemetry_replay import replay


def test_vendor_pps_arbitration_with_both_inputs_active(tmp_path):
    rtl = ROOT / "fpga/top/b200"
    subprocess.run(
        ["iverilog", "-g2012", "-s", "vendor_pps_tb", "-o", "sim",
         str(ROOT / "tests/rtl/vendor_pps_tb.sv"), str(rtl / "pps_switch.v"),
         str(rtl / "edge_detect.v")],
        cwd=tmp_path, check=True,
    )
    trace = subprocess.check_output(["vvp", "sim"], cwd=tmp_path, text=True)
    events = []
    for line in trace.splitlines():
        if line.startswith(("EDGE ", "SELECT ")):
            action, time, source = line.split()
            events.append({
                "kind": "pps" if action == "EDGE" else "select_pps",
                "t_ns": int(time), "source": source,
            })
    # Compare the observed output against both inputs. While both
    # sources continue toggling, the external edges also reach output.
    by_source = {
        source: [event["t_ns"] for event in events
                 if event["kind"] == "pps" and event["source"] == source]
        for source in ("gnss", "external", "selected_output")
    }
    assert by_source == {
        "gnss": [20, 220, 420],
        "external": [120, 320, 420],
        "selected_output": [25, 145, 245, 345, 425],
    }
    settings = {
        "control_defaults": {}, "adc_bits": 12, "counter_bits": 16,
        "threshold": 2000, "pps_max_age_ns": 300,
    }
    result = list(replay(events, settings))
    assert [row["selected_source"] for row in result if row["kind"] == "select_pps"] == [
        "gnss", "external", "gnss", "external", "gnss",
    ]
    assert result[-1]["sources"]["gnss"]["live"]
    assert result[-1]["sources"]["external"]["live"]
