import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from bench_tracking import measure


def capture(root, name, centre, amplitude, gain=25):
    rate, size, offset = 96000, 321, 11000
    signal = amplitude * np.exp(2j * np.pi * offset / rate * np.arange(size)) + (0.07 + 0.04j)
    np.asarray(signal, dtype="<c8").tofile(root / f"{name}.iq")
    (root / f"{name}.json").write_text(json.dumps({
        "origin": "synthetic", "generator": "test bench", "seed": None,
        "channels": 1, "sample_count": size, "sample_rate_hz": rate,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "gain_db": gain, "centre_frequency_hz": centre, "discontinuities": [],
    }))
    return [f"{name}.iq", f"{name}.json"]


def test_normalises_per_frequency_and_reports_repeatability(tmp_path):
    runs = []
    for i, (centre, reference, loss) in enumerate([
        (100e6, 0.05, -6), (100e6, 0.09, -8), (101e6, 0.03, -40),
        (102e6, 0.2, -30),
    ]):
        runs.append({
            "through": capture(tmp_path, f"through{i}", centre, reference),
            "dut": capture(tmp_path, f"dut{i}", centre, reference * 10 ** (loss / 20)),
            "noise": capture(tmp_path, f"noise{i}", centre, 0.0002),
            "tone_offset_hz": 11000,
        })
    spec = tmp_path / "sweep.json"
    spec.write_text(json.dumps({"runs": runs[::-1]}))
    output = tmp_path / "results"
    subprocess.run([sys.executable, str(SCRIPTS / "bench_tracking.py"), str(spec),
                    str(output)], check=True)
    result = json.loads((output / "tracking.json").read_text())
    first, unresolved, last = result["points"]
    assert first["frequency_hz"] == 100011000
    assert first["mean_response_db"] == pytest.approx(-7, abs=1e-5)
    assert first["repeatability_stddev_db"] == pytest.approx(2**0.5, abs=1e-5)
    assert unresolved["resolved_runs"] == 0
    assert unresolved["mean_response_db"] is None
    assert last["mean_response_db"] == pytest.approx(-30, abs=1e-4)
    assert len(result["inputs"]) == 25


def test_rejects_receiver_gain_mismatch(tmp_path):
    spec = tmp_path / "sweep.json"
    spec.write_text(json.dumps({"runs": [{
        "through": capture(tmp_path, "through", 100e6, 0.2),
        "dut": capture(tmp_path, "dut", 100e6, 0.1, gain=20),
        "tone_offset_hz": 11000,
    }]}))
    with pytest.raises(ValueError, match="gain_db"):
        measure(spec, 0)


@pytest.mark.parametrize("failure", [
    None, "gain_db", "stimulus_sha256", "fx3_requested_sha256", "Complete TX", "both through_tx",
])
def test_tracking_checks_hardware_transmitter_records(tmp_path, failure):
    spec = tmp_path / "sweep.json"
    run = {"tone_offset_hz": 11000}
    for role, amplitude in (("through", 0.2), ("dut", 0.1), ("noise", 0.0001)):
        run[role] = capture(tmp_path, role, 100e6, amplitude)
        metadata = tmp_path / run[role][1]
        body = json.loads(metadata.read_text())
        body.update(origin="hardware", antenna="RX2", device_serial="test-A",
                    analogue_bandwidth_hz=80000, clock_source="external",
                    fpga_sha256="0" * 64, uhd_version="simulated",
                    overflow_events=[], stimulus_id="test-tone")
        metadata.write_text(json.dumps(body))
    base_tx = {
        "stimulus": {"path": "tone.iq", "sha256": "c" * 64},
        "fpga_sha256": "d" * 64, "uhd_version": "simulated",
        "device_serial": "test-B", "device_channel": 0,
        "sample_rate_hz": 1000000, "centre_frequency_hz": 100011000,
        "gain_db": 10, "clock_source": "external", "time_source": "external",
        "host_samples_accepted": 32000, "requested_sample_count": 32000,
    }
    for role in ("through", "dut"):
        tx = {**base_tx, "device_start_seconds": 10 if role == "through" else 20}
        if role == "dut":
            if failure == "gain_db":
                tx["gain_db"] += 1
            elif failure == "stimulus_sha256":
                tx["stimulus"] = {"sha256": "e" * 64}
            elif failure == "fx3_requested_sha256":
                tx["fx3_requested_sha256"] = "e" * 64
            elif failure == "Complete TX":
                tx["host_samples_accepted"] -= 1
            elif failure == "both through_tx":
                continue
        run[f"{role}_tx"] = f"{role}-tx.json"
        (tmp_path / run[f"{role}_tx"]).write_text(json.dumps(tx))
    spec.write_text(json.dumps({"runs": [run]}))
    if failure:
        with pytest.raises(ValueError, match=failure):
            measure(spec, 0)
    else:
        result = measure(spec, 0)
        [point] = result["points"]
        assert point["mean_response_db"] == pytest.approx(-6.0206, abs=1e-5)
        assert point["transmitter_settings"]["stimulus_sha256"] == "c" * 64
        assert len(result["inputs"]) == 9
