import csv
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from replay_survey import replay


def test_replay_c2a_captures_keeps_gaps_and_rejects_changed_gain(tmp_path):
    captures = []
    for index, lo in enumerate((100e6, 200e6)):
        path = tmp_path / f"tune-{index}.json"
        path.write_text(json.dumps({
            "serial": "fixture", "fpga_build_id": "0123456789abcdef",
            "channel": 0, "sample_rate_hz": 56e6, "gain_db": 20,
            "bandwidth_hz": 40e6, "clock_source": "internal", "antenna": "RX2",
            "window": "periodic Hamming", "tag": index, "centre_frequency_hz": lo,
            "reports": [{
                "channel": 0, "tag": index, "sequence": 0, "tick": 3,
                "average_log2": 1, "flags": 0,
                "mean_power": [10] * 1024, "peak_power": [20] * 1024,
            }],
        }))
        captures.append({"path": path.name, "first_stable_tick": 3})
    manifest = tmp_path / "replay.json"
    manifest.write_text(json.dumps({
        "low_hz": 100e6, "high_hz": 200e6, "points": 3, "captures": captures,
    }))
    output = tmp_path / "survey.csv"
    assert replay(manifest, output)["accepted_reports"] == 2
    with output.open() as file:
        rows = list(csv.DictReader(file))
    assert [row["covered"] for row in rows] == ["True", "False", "True"]
    assert [float(rows[index]["peak_power"]) for index in (0, 2)] == [20, 20]

    changed = json.loads(path.read_text())
    changed["gain_db"] = 15
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="Inconsistent receiver settings"):
        replay(manifest, tmp_path / "rejected.csv")
