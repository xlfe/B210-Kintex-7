import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from bench_reflection import calibrate, measure


def test_recovers_delayed_reflection_from_coherent_iq(tmp_path):
    rate, count, offset = 96000, 321, 11000
    rf = np.array([101, 103, 105]) * 1e6
    delay = 25e-9
    expected = 0.63 * np.exp(-2j * np.pi * rf * delay)
    tone = np.exp(2j * np.pi * offset / rate * np.arange(count))
    points = []
    for i, (frequency, dut) in enumerate(zip(rf, expected)):
        point = {"tone_offset_hz": offset}
        for j, (name, gamma) in enumerate(zip(("open", "short", "load", "dut"), (1, -1, 0, dut))):
            reference = (0.28 + 0.01 * j) * np.exp(0.73j * j)
            leakage = 0.11 - 0.05j
            tracking = 0.51 + 0.16j
            mismatch = 0.12 - 0.09j
            measured = leakage + tracking * gamma / (1 - mismatch * gamma)
            signal = np.column_stack((reference * tone + 0.03j,
                                      reference * measured * tone - 0.05))
            iq = f"{name}-{i}.iq"
            sidecar = f"{name}-{i}.json"
            signal.astype("<c8").tofile(tmp_path / iq)
            (tmp_path / sidecar).write_text(json.dumps({
                "origin": "synthetic", "generator": "bridge model", "seed": None,
                "channels": 2, "sample_count": count, "sample_rate_hz": rate,
                "format": "cf32", "iq_order": "IQ", "byte_order": "little",
                "full_scale": 1, "centre_frequency_hz": frequency - offset,
                "discontinuities": [],
            }))
            point[name] = [iq, sidecar]
        points.append(point)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"points": points[::-1]}))
    output = tmp_path / "out"
    subprocess.run([sys.executable, str(SCRIPTS / "bench_reflection.py"), str(spec),
                    str(output), "--min-reference", "0.1"], check=True)
    body = json.loads((output / "reflection.json").read_text())
    fitted = np.array([complex(*p["reflection_coefficient"]) for p in body["points"]])
    np.testing.assert_allclose(fitted, expected, atol=1e-7)
    estimated_delay = -np.diff(np.unwrap(np.angle(fitted))) / (2 * np.pi * np.diff(rf))
    np.testing.assert_allclose(estimated_delay, delay, atol=1e-14)
    assert len(body["inputs"]) == 25
    with pytest.raises(ValueError, match="Reference tone"):
        measure(spec, 0, 1, 0.5)


def test_rejects_indistinguishable_standards():
    with pytest.raises(ValueError, match="well-conditioned"):
        calibrate([0.2, 0.2, 0.2], 0.1)


@pytest.mark.parametrize("transmission", [False, True])
def test_nonideal_standards_and_through_phase(tmp_path, transmission):
    rate, count, offset = 96000, 573, 11000
    frequency = 110e6
    expected = 0.44 * np.exp(-0.73j)
    models = {"open": 0.92 - 0.05j, "short": -0.89 + 0.07j, "load": 0.04 + 0.01j}
    nominal = 0.87 * np.exp(-0.2j)
    point = {"tone_offset_hz": offset}
    if transmission:
        standards = {"through": nominal}
        point["through_coefficient"] = [nominal.real, nominal.imag]
    else:
        standards = models
        point["standard_reflection_coefficients"] = {
            name: [value.real, value.imag] for name, value in models.items()
        }
    tone = np.exp(2j * np.pi * offset / rate * np.arange(count))
    for i, (name, physical) in enumerate({**standards, "dut": expected}.items()):
        reference = (0.5 + i * 0.01) * np.exp(0.61j * i)
        if transmission:
            ratio = (0.65 - 0.20j) * physical
        else:
            ratio = (0.02 + 0.17j) + (0.39 - 0.10j) * physical / (1 + 0.09j * physical)
        iq, sidecar = f"{name}.iq", f"{name}.json"
        np.column_stack((reference * tone, reference * ratio * tone + 0.02)).astype("<c8").tofile(tmp_path / iq)
        (tmp_path / sidecar).write_text(json.dumps({
            "origin": "synthetic", "generator": "coherent calibration fixture", "seed": None,
            "channels": 2, "sample_count": count, "sample_rate_hz": rate,
            "format": "cf32", "iq_order": "IQ", "byte_order": "little",
            "full_scale": 1, "centre_frequency_hz": frequency - offset, "discontinuities": [],
        }))
        point[name] = [iq, sidecar]
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"points": [point]}))
    output = tmp_path / "out"
    subprocess.run([sys.executable, str(SCRIPTS / "bench_reflection.py"), str(spec), str(output),
                    "--min-reference", "0.1", *(["--transmission"] if transmission else [])],
                   check=True)
    kind = "transmission" if transmission else "reflection"
    report = json.loads((output / f"{kind}.json").read_text())
    [result] = report["points"]
    assert complex(*result[f"{kind}_coefficient"]) == pytest.approx(expected, abs=1e-7)
    assert result["phase_degrees"] == pytest.approx(np.rad2deg(-0.73), abs=1e-5)
