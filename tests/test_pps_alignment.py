import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def test_alignment_keeps_missing_and_ambiguous_edges_visible(tmp_path):
    capture = tmp_path / "edges.json"
    capture.write_text(json.dumps({
        "start_ns": 0, "end_ns": 5000, "reference": "external",
        "edges_ns": {
            "external": [10, 1000, 2000, 3000, 4000],
            "selected_output": [11, 1010, 1980, 2010, 3500, 3995],
        },
        "utc_readback": {
            "device_tick_rate_hz": 56_000_000,
            "observations": [
                {"reference_ns": 1000, "utc_epoch_s": 1_800_000_000,
                 "device_time_ticks": 100_800_000_000_000_003},
                {"reference_ns": 2000, "utc_epoch_s": 1_800_000_001,
                 "device_time_ticks": 100_800_000_056_000_002},
            ],
        },
    }))
    output = tmp_path / "out"
    subprocess.run([
        sys.executable, str(ROOT / "scripts/pps_alignment.py"), str(capture),
        str(output), "--window-ns", "25",
    ], check=True)
    result = json.loads((output / "measurements.json").read_text())
    assert result["reference_edges_excluded_at_boundary"] == 1
    measured = result["channels"]["selected_output"]
    assert measured["matched"] == [
        {"reference_ns": 1000, "offset_ns": 10}, {"reference_ns": 4000, "offset_ns": -5},
    ]
    assert measured["missing_reference_ns"] == [3000]
    assert measured["ambiguous"] == [{"reference_ns": 2000, "edges_ns": [1980, 2010]}]
    assert measured["outside_complete_windows_ns"] == [11, 3500]
    assert measured["offset_median_ns"] == 2.5
    utc = result["utc_readback"]["observations"]
    assert [item["device_minus_utc_ticks"] for item in utc] == [3, 2]
    assert [item["offset_change_ticks"] for item in utc] == [None, -1]
