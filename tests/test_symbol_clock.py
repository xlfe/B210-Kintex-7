from pathlib import Path
import sys

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import b210_dpsk
import b210_fsk


@pytest.mark.parametrize(("mode", "ppm"), [("4fsk", 875), ("pi4-dqpsk", -920)])
def test_constant_symbol_clock_error_over_long_burst(tmp_path, mode, ppm):
    rng = np.random.default_rng(3459)
    rate, baud, lead = 500000, 4800, 27.1
    period = rate / baud * (1 + ppm * 1e-6)
    labels = rng.integers(4, size=2048)
    tones = np.array([-4500, -1500, 1500, 4500])
    if mode == "4fsk":
        boundaries = lead + period * np.arange(labels.size + 1)
        n = np.arange(int(np.ceil(boundaries[-1])) + 1)
        phase = np.r_[0.0, np.cumsum(tones[labels]) * period]
        iq = np.exp(2j * np.pi * np.interp(n, boundaries, phase) / rate)
    else:
        phases = np.r_[0.0, np.cumsum(np.deg2rad(np.array([45, 135, -135, -45])[labels]))]
        boundaries = lead + period * np.arange(phases.size + 1)
        n = np.arange(int(np.ceil(boundaries[-1])))
        indices = np.searchsorted(boundaries, n, side="right") - 1
        iq = np.where(indices >= 0, np.exp(1j * phases[indices]), 0)
    path = tmp_path / "capture.iq"
    iq.astype("<c8").tofile(path)
    metadata = {
        "origin": "synthetic", "generator": "symbol clock error fixture", "seed": 3459,
        "channels": 1, "sample_count": iq.size, "sample_rate_hz": rate,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "discontinuities": [],
    }
    if mode == "4fsk":
        decoder, args = b210_fsk.decode, (path, metadata, 0, baud, tones, 32768)
        first = lead + 1
    else:
        decoder, args = b210_dpsk.decode, (path, metadata, 0, baud, mode, 0, 32768)
        first = lead + period
    [fixed] = decoder(*args)
    assert fixed["symbol_indices"] != labels[:len(fixed["symbol_indices"])].tolist()

    [fit] = decoder(*args, max_clock_ppm=1200)
    assert fit["samples_per_symbol"] == pytest.approx(period, rel=20e-6)
    assert fit["first_input_sample_index"] == pytest.approx(first, abs=2)
    recovered = fit["symbol_indices"]
    assert len(recovered) >= labels.size - 1
    assert recovered == labels[:len(recovered)].tolist()
