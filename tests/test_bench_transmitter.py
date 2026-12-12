import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from bench_transmitter import measure


def capture(root, name, amplitude, deviation, gain=20):
    rate, count = 96000, 96001
    offset = 8025
    instant = offset + deviation * np.sin(2 * np.pi * 1000 * np.arange(count) / rate)
    iq = root / f"{name}.iq"
    sidecar = root / f"{name}.json"
    (amplitude * np.exp(2j * np.pi * np.cumsum(instant) / rate)).astype("<c8").tofile(iq)
    sidecar.write_text(json.dumps({
        "origin": "synthetic", "generator": "transmitter FM fixture", "seed": None,
        "channels": 1, "sample_count": count, "sample_rate_hz": rate,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "centre_frequency_hz": 144e6, "gain_db": gain, "discontinuities": [],
    }))
    return iq, sidecar


def test_cli_measures_fm_against_cw_reference(tmp_path):
    iq, meta = capture(tmp_path, "fm", 0.25, 2500)
    ref = capture(tmp_path, "cw", 0.5, 0)
    output = tmp_path / "out"
    subprocess.run([sys.executable, str(SCRIPTS / "bench_transmitter.py"),
                    str(iq), str(meta), str(output), "--expected-rf", "144008000",
                    "--fft-size", "9600", "--reference", *map(str, ref)], check=True)
    body = json.loads((output / "transmitter.json").read_text())
    metrics = body["metrics"]
    assert metrics["frequency_error_hz"] == pytest.approx(25, abs=1e-4)
    assert metrics["relative_power_db"] == pytest.approx(-6.0206, abs=1e-5)
    assert metrics["positive_deviation_hz"] == pytest.approx(2500, abs=0.002)
    assert metrics["negative_deviation_hz"] == pytest.approx(2500, abs=0.002)
    assert metrics["rms_deviation_hz"] == pytest.approx(2500 / np.sqrt(2), abs=0.002)
    assert metrics["occupied_bandwidth_99_hz"] == pytest.approx(8000, abs=30)
    assert metrics["spectrum_segments"] == 10
    assert len(body["inputs"]) == 4


def test_rejects_mismatched_reference_gain(tmp_path):
    candidate = capture(tmp_path, "fm", 0.25, 2500)
    ref = capture(tmp_path, "cw", 0.5, 0, gain=15)
    with pytest.raises(ValueError, match="gain_db"):
        measure(*candidate, 0, 144008000, 9600, ref)
