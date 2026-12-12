import json
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from offline_measure import create_fixture, measure_iq


def test_synthetic_dc_and_psd(tmp_path):
    fixture = tmp_path / "fixture"
    create_fixture(fixture)
    metadata = json.loads((fixture / "capture.json").read_text())
    frequency, density, result = measure_iq(fixture / "capture.iq", metadata, 0, 4096)
    assert result["dc_i"] == pytest.approx(0.125)
    assert result["dc_q"] == pytest.approx(-0.0625)
    assert result["psd_segments"] == 8
    assert frequency[density.argmax()] == pytest.approx(8192)
    assert density.sum() * (frequency[1] - frequency[0]) == pytest.approx(
        0.125**2 + 0.0625**2 + 0.25**2, abs=1e-5
    )


def test_channel_layout_and_discontinuities(tmp_path):
    path = tmp_path / "input.iq"
    samples = np.tile([100, 200, -512, 1024], (11, 1)).astype(">i2")
    samples.tofile(path)
    metadata = {
        "origin": "synthetic", "format": "sc16", "byte_order": "big",
        "iq_order": "QI", "channels": 2, "sample_count": 11,
        "sample_rate_hz": 32, "full_scale": 32768, "discontinuities": [3, 7],
        "generator": "constant", "seed": None,
    }
    _, _, result = measure_iq(path, metadata, 1, 4)
    assert result["dc_i"] == pytest.approx(1024 / 32768)
    assert result["dc_q"] == pytest.approx(-512 / 32768)
    assert result["psd_samples"] == 8
    assert result["sc16_rail_counts"] == {"i_min": 0, "i_max": 0, "q_min": 0, "q_max": 0}
    with pytest.raises(ValueError, match="length"):
        measure_iq(path, dict(metadata, sample_count=12), 1, 4)


def test_clipped_sc16_tone_preserves_signed_rails(tmp_path):
    path = tmp_path / "clipped.iq"
    # A quarter-rate complex tone at twice full scale clips on both axes.
    rails = np.array([[32767, 0], [0, 32767], [-32768, 0], [0, -32768]], dtype="<i2")
    np.tile(rails, (16, 1)).tofile(path)
    metadata = {
        "origin": "synthetic", "format": "sc16", "byte_order": "little",
        "iq_order": "IQ", "channels": 1, "sample_count": 64,
        "sample_rate_hz": 64, "full_scale": 32768, "discontinuities": [],
        "generator": "clipped quarter-rate tone", "seed": None,
    }
    frequency, density, result = measure_iq(path, metadata, 0, 16)
    assert result["dc_i"] == pytest.approx(-1 / (4 * 32768))
    assert result["dc_q"] == pytest.approx(-1 / (4 * 32768))
    assert result["sc16_rail_counts"] == {"i_min": 16, "i_max": 16, "q_min": 16, "q_max": 16}
    assert frequency[density.argmax()] == 16
