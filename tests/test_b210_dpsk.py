import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from b210_dpsk import ALPHABETS, recover


def waveform(labels, alphabet, period, lead):
    phase = np.r_[0, np.cumsum(np.deg2rad(np.asarray(alphabet)[labels]))]
    return np.r_[np.zeros(lead), np.repeat(np.exp(1j * (phase + 0.73)), period)]


@pytest.mark.parametrize("mode", list(ALPHABETS))
def test_snr_sweep(mode):
    rng = np.random.default_rng(912)
    alphabet = ALPHABETS[mode]
    labels = rng.integers(len(alphabet), size=8192)
    clean = waveform(labels, alphabet, 10, 7)
    noise = (rng.normal(size=clean.size) + 1j * rng.normal(size=clean.size)) / np.sqrt(2)
    errors = []
    for snr in (-3, 3, 12, np.inf):
        first, scores = recover(clean + noise * 10 ** (-snr / 20), 10, alphabet)
        assert first == 17
        errors.append(int(np.count_nonzero(scores.argmax(axis=1) != labels)))
        if np.isinf(snr):
            expected = np.cos(np.deg2rad(np.asarray(alphabet)[labels, None] - alphabet))
            np.testing.assert_allclose(scores, expected, atol=1e-8)
    print(mode, errors)
    assert errors[0] > errors[1] >= errors[2] == errors[3] == 0


def test_cli_gap_and_carrier_correction(tmp_path):
    alphabet = ALPHABETS["pi4-dqpsk"]
    labels = np.tile([0, 3, 1, 2], 20)
    burst = waveform(labels, alphabet, 10, 5)
    rate = 48000
    offset = 1350
    iq = np.r_[burst, burst * np.exp(2j)]
    iq *= np.exp(2j * np.pi * offset / rate * np.arange(iq.size))
    source = tmp_path / "capture.iq"
    np.column_stack((iq.real, iq.imag)).astype("<f4").tofile(source)
    sidecar = tmp_path / "capture.json"
    sidecar.write_text(json.dumps({
        "origin": "synthetic", "generator": "differential phase steps", "seed": None,
        "channels": 1, "sample_count": iq.size, "sample_rate_hz": rate,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "discontinuities": [burst.size],
    }))
    output = tmp_path / "symbols.jsonl"
    subprocess.run([
        sys.executable, str(SCRIPTS / "b210_dpsk.py"), str(source), str(sidecar), str(output),
        "--symbol-rate", "4800", "--mode", "pi4-dqpsk", "--carrier-offset", str(offset),
        "--block-size", "33",
    ], check=True)
    header, *spans = map(json.loads, output.read_text().splitlines())
    assert header["phase_steps_degrees"] == list(alphabet)
    assert [span["first_input_sample_index"] for span in spans] == [15, burst.size + 15]
    for span in spans:
        assert span["symbol_indices"] == list(labels)


@pytest.mark.parametrize("rate", [500000, 1000000, 2000000])
def test_native_c2c_differential_symbols(tmp_path, rate):
    from b210_dpsk import decode

    rng = np.random.default_rng(331)
    mode = "pi4-dqpsk"
    alphabet = np.array(ALPHABETS[mode])
    labels = rng.integers(alphabet.size, size=256)
    phases = np.r_[0.0, np.cumsum(np.deg2rad(alphabet[labels]))]
    period = rate / 4800
    lead, offset = 15.25, 1740
    edges = lead + period * np.arange(phases.size + 1)
    n = np.arange(int(np.ceil(edges[-1])))
    symbol_indices = np.searchsorted(edges, n, side="right") - 1
    values = np.where(symbol_indices >= 0,
                      np.exp(1j * phases[symbol_indices] + 2j * np.pi * offset / rate * n),
                      0)
    path = tmp_path / "burst.iq"
    values.astype("<c8").tofile(path)
    metadata = {
        "origin": "synthetic", "generator": "fractional symbol timing", "seed": 331,
        "format": "cf32", "byte_order": "little", "iq_order": "IQ",
        "channels": 1, "sample_count": n.size, "sample_rate_hz": rate,
        "full_scale": 1, "discontinuities": [],
    }
    [result] = decode(path, metadata, 0, 4800, mode, offset, 1009)
    assert result["samples_per_symbol"] == period
    assert result["first_input_sample_index"] == pytest.approx(lead + period, abs=1)
    assert len(result["symbol_indices"]) >= len(labels) - 1
    assert result["symbol_indices"] == labels[:len(result["symbol_indices"])].tolist()
