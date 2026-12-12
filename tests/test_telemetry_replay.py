import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from telemetry_replay import decode_nmea, replay


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_telemetry_fixture():
    events = [json.loads(line) for line in (FIXTURES / "telemetry-events.jsonl").read_text().splitlines()]
    settings = json.loads((FIXTURES / "telemetry-settings.json").read_text())
    result = list(replay(events, settings))
    assert result[2]["active"] == {"decimation": 1, "profile": "bypass"}
    assert result[2]["pending"] == {"decimation": 7, "profile": "candidate"}
    assert result[3]["active"] == result[2]["pending"]
    assert result[5]["pending"] == {}
    assert result[5]["active"] == result[2]["active"]
    assert result[9]["sample_out"] == [-2048, 2047]
    assert result[10]["monitor"] == {
        "peak": 2048, "clipped_i": 3, "clipped_q": 3, "threshold_events": 3,
        "sticky_clip": True, "sticky_threshold": True,
    }
    assert not any(result[11]["monitor"].values())
    assert result[12]["checksum_valid"] is True
    assert result[12]["satellites"] == "08"
    assert result[13]["checksum_valid"] is False
    assert result[19]["sources"]["selected_output"]["period_ns"] == 1_000_000_000
    assert result[21]["sources"]["gnss"] == {
        "count": 2, "age_ns": 1_600_000_000, "period_ns": 1_000_000_000,
        "seen": True, "live": False, "reacquisitions": 0,
    }
    assert result[22]["selection_changes"] == 1
    assert result[23]["sources"]["gnss"]["reacquisitions"] == 1
    assert result[-1]["sources"]["gnss"]["period_ns"] == 1_000_000_000
    assert result[-1]["selected_source"] == "external"


def test_nmea_validation_and_time_order():
    rmc = "$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A"
    assert decode_nmea(rmc)["utc_date"] == "230394"
    assert not decode_nmea("$NO_CHECKSUM")["checksum_valid"]
    settings = json.loads((FIXTURES / "telemetry-settings.json").read_text())
    with pytest.raises(ValueError, match="non-decreasing"):
        list(replay([{"t_ns": 2, "kind": "read_pps"}, {"t_ns": 1, "kind": "read_pps"}], settings))
