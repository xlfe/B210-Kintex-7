import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from receiver_measure import compare_dc, measure_sweep


def write_capture(root, name, signal, **extra):
    iq = root / f"{name}.iq"
    metadata = root / f"{name}.json"
    np.asarray(signal, dtype="<c8").tofile(iq)
    metadata.write_text(json.dumps({
        "origin": "synthetic", "format": "cf32", "byte_order": "little", "iq_order": "IQ",
        "channels": 1, "sample_count": len(signal), "sample_rate_hz": 65536,
        "full_scale": 1, "discontinuities": [], "generator": "known tone and DC",
        "seed": None, "stimulus_id": "synthetic fixture", **extra,
    }))
    return iq, metadata


def test_matched_dc_cli(tmp_path):
    tone = 0.3 * np.exp(2j * np.pi * np.arange(65536) / 16)
    baseline = write_capture(tmp_path, "baseline", tone + 0.125 - 0.0625j)
    candidate = write_capture(tmp_path, "candidate", tone + 0.6442 * (0.125 - 0.0625j))
    out = tmp_path / "out"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/receiver_measure.py"), "dc",
         *map(str, (*baseline, *candidate)), str(out)], check=True,
    )
    result = json.loads((out / "measurements.json").read_text())
    assert result["evidence"] == "synthetic"
    assert result["baseline"]["i_fs"] == pytest.approx(0.125)
    assert result["magnitude_reduction_percent"] == pytest.approx(35.58, abs=1e-5)
    assert len(json.loads((out / "manifest.json").read_text())["inputs"]) == 4


def test_comparison_rejects_changed_conditions_and_gaps(tmp_path):
    baseline = write_capture(tmp_path, "baseline", [0.25j] * 256)
    changed = write_capture(tmp_path, "changed", [0.25j] * 256, gain_db=1)
    with pytest.raises(ValueError, match="gain_db"):
        compare_dc((*baseline, *changed), 0)
    tracked = write_capture(tmp_path, "tracked", [0.25j] * 256, dc_tracking_requested="on")
    untracked = write_capture(tmp_path, "untracked", [0.25j] * 256, dc_tracking_requested="off")
    with pytest.raises(ValueError, match="dc_tracking_requested"):
        compare_dc((*tracked, *untracked), 0)
    tuned = write_capture(tmp_path, "tuned", [0.25j] * 256, actual_rf_frequency_hz=100e6)
    offset = write_capture(tmp_path, "offset", [0.25j] * 256, actual_rf_frequency_hz=101e6)
    with pytest.raises(ValueError, match="actual_rf_frequency_hz"):
        compare_dc((*tuned, *offset), 0)
    gapped = write_capture(tmp_path, "gapped", [0.25j] * 256, discontinuities=[8])
    with pytest.raises(ValueError, match="Contiguous capture required"):
        compare_dc((*baseline, *gapped), 0)
    partial = write_capture(tmp_path, "partial", [0.25j] * 256, requested_sample_count=512)
    with pytest.raises(ValueError, match="Completed capture required"):
        compare_dc((*baseline, *partial), 0)
    malformed = write_capture(tmp_path, "malformed", [0.25j] * 256, gain_db="0")
    with pytest.raises(ValidationError, match="number"):
        compare_dc((*baseline, *malformed), 0)
    infinite = write_capture(tmp_path, "infinite", [0.25j] * 256, gain_db=math.inf)
    with pytest.raises(ValueError, match="finite gain_db"):
        compare_dc((*infinite, *infinite), 0)


def test_calibrated_sweep_cli(tmp_path):
    samples = np.arange(70013)
    points = []
    expected = {1201: 0, -11801: -1, 29001: -38, -29001: -40}
    for index, (offset, gain) in enumerate(expected.items()):
        input_level = -30 - index * 3
        amplitude = 0.25 * 10 ** ((input_level + 30 + gain) / 20)
        fit_offset = offset + 12.5 if index == 1 else offset
        signal = (0.125 - 0.0625j) + amplitude * np.exp(2j * np.pi * fit_offset * samples / 65536)
        iq, metadata = write_capture(tmp_path, f"point-{index}", signal)
        points.append({
            "iq": iq.name, "metadata": metadata.name,
            "offset_hz": offset, "input_dbm": input_level,
        })
        if index == 1:
            points[-1]["fit_offset_hz"] = fit_offset
    spec = tmp_path / "sweep.json"
    spec.write_text(json.dumps({
        "reference_offset_hz": 1201, "passband_edge_hz": 25000,
        "stopband_edge_hz": 28000, "points": points,
    }))
    out = tmp_path / "out"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/receiver_measure.py"), "sweep", str(spec), str(out)],
        check=True,
    )
    result = json.loads((out / "measurements.json").read_text())
    assert result["passband_sampled_ripple_db"] == pytest.approx(1, abs=1e-5)
    assert result["stopband_sampled_rejection_db"] == pytest.approx(38, abs=1e-5)
    assert next(p for p in result["points"] if p["offset_hz"] == -11801)["fit_offset_hz"] == -11788.5
    for point in result["points"]:
        assert math.isclose(point["relative_gain_db"], expected[point["offset_hz"]], abs_tol=1e-5)


def test_sweep_withholds_rejection_below_generator_off_margin(tmp_path):
    points = []
    for index, (offset, amplitude) in enumerate(((1201, 0.25), (-29001, 0.001))):
        basis = np.exp(2j * np.pi * offset * np.arange(2048) / 65536)
        tone, sidecar = write_capture(tmp_path, f"on-{index}", amplitude * basis)
        noise, noise_sidecar = write_capture(tmp_path, f"off-{index}", 0.0005 * basis)
        points.append({
            "offset_hz": offset, "input_dbm": -30, "iq": tone.name, "metadata": sidecar.name,
            "noise_iq": noise.name, "noise_metadata": noise_sidecar.name,
        })
    spec = tmp_path / "sweep.json"
    spec.write_text(json.dumps({
        "reference_offset_hz": 1201, "passband_edge_hz": 25000,
        "stopband_edge_hz": 28000, "points": points,
    }))
    result, inputs = measure_sweep(spec, 0)
    assert len(inputs) == 9
    assert result["stopband_sampled_rejection_db"] is None
    unresolved, reference = result["points"]
    assert unresolved["generator_off_dbfs"] == pytest.approx(20 * math.log10(0.0005))
    assert not unresolved["resolved"]
    assert unresolved["relative_gain_db"] is None
    assert reference["resolved"]


def test_cic_pair_statistics_and_mode_provenance(tmp_path):
    from receiver_measure import measure_cic_pairs

    order = []
    for pair, modes in enumerate((("vendor", "rne"), ("rne", "vendor"), ("vendor", "rne")), 1):
        for position, mode in enumerate(modes, 1):
            directory = f"{pair:03d}-{position}-{mode}"
            order.append({"pair": pair, "position": position, "mode": mode, "directory": directory})
            path = tmp_path / directory
            path.mkdir()
            i_delta = pair / 32 if mode == "rne" else 0
            iq, _ = write_capture(
                path, "capture", [0.25 + i_delta + 0.125j] * 128,
                rx_cic_pair=pair, rx_cic_position=position, rx_cic_mode=mode,
                rx_cic_order_seed=210, fpga_sha256="a" * 64, fpga_build_id="1234",
                uhd_version="mock",
            )
            iq.rename(path / "capture.iq")
    (tmp_path / "capture-order.json").write_text(json.dumps({
        "pair_count": 3, "seed": 210, "order": order,
    }))
    result, inputs = measure_cic_pairs(tmp_path, 0)
    assert len(inputs) == 13
    assert result["rne_minus_vendor"]["i_fs"]["mean"] == pytest.approx(0.0625)
    assert result["rne_minus_vendor"]["i_fs"]["ci95"] == pytest.approx([-0.01512930349, 0.14012930349])
    assert result["rne_minus_vendor"]["q_fs"]["ci95"] == [0.0, 0.0]

    corrupt = tmp_path / "001-2-rne" / "capture.json"
    payload = json.loads(corrupt.read_text())
    payload["fpga_build_id"] = "wrong"
    corrupt.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="fpga_build_id"):
        measure_cic_pairs(tmp_path, 0)
