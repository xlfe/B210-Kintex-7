import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from bench_mode_vectors import write_vector
from bench_receiver_errors import measure


def test_cli_reports_errors_and_unscored_bursts_separately(tmp_path):
    vector = tmp_path / "vector"
    write_vector(vector, "4fsk", 42)
    reports = tmp_path / "clean.jsonl"
    subprocess.run([sys.executable, str(SCRIPTS / "b210_fsk.py"),
                    str(vector / "capture.iq"), str(vector / "capture.json"), str(reports),
                    "--symbol-rate", "4800", "--tones", "-4500", "-1500", "1500", "4500"], check=True)
    header, span = [json.loads(line) for line in reports.read_text().splitlines()]

    def trial(name, *spans):
        path = tmp_path / f"{name}.jsonl"
        path.write_text("".join(json.dumps(value) + "\n" for value in (header, *spans)))
        return path.name

    labels = span["symbol_indices"].copy()
    labels[40] ^= 3
    labels[50] ^= 1
    wrong = trial("bad", {**span, "symbol_indices": labels})
    truncated = trial("short", {**span, "symbol_indices": labels[:100]})
    missing = trial("missing")
    ambiguous = trial("ambiguous", span, span)
    spec = tmp_path / "trials.json"
    spec.write_text(json.dumps({
        "fixture": "vector/capture.json", "prefix_symbols": 32, "max_prefix_errors": 2,
        "tone_bit_mapping": [0, 1, 2, 3],
        "trials": [{"input_dbm": level, "symbols": name} for level, name in [
            (-90, reports.name), (-105, wrong), (-105, missing), (-105, truncated),
            (-110, ambiguous),
        ]],
    }))
    output = tmp_path / "out"
    subprocess.run([sys.executable, str(SCRIPTS / "bench_receiver_errors.py"),
                    str(spec), str(output)], check=True)
    result = json.loads((output / "receiver-errors.json").read_text())
    low, weak, strong = result["levels"]
    assert strong["conditional_ber"] == 0
    assert weak["scored_bursts"] == 1
    assert weak["unscored_bursts"] == 2
    assert weak["payload_bit_errors"] == 3
    assert weak["trials"][0]["symbol_errors"] == 2
    assert {t["status"] for t in weak["trials"]} == {"scored", "truncated", "missed"}
    assert weak["conditional_ber"] == pytest.approx(3 / (2 * (256 - 32)))
    assert low["conditional_ber"] is None
    assert low["trials"][0]["status"] == "ambiguous"
    config = json.loads(spec.read_text())
    config["trials"].append(config["trials"][0])
    spec.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="Duplicate trial"):
        measure(spec)
