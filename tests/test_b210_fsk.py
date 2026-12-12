import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from b210_fm import discriminator_spans
from b210_fsk import recover


@pytest.mark.parametrize("tones", [[-1500, 1500], [-4500, -1500, 1500, 4500]])
def test_symbol_error_sweep(tones):
    rng = np.random.default_rng(20261204)
    rate, period, lead = 48000, 10, 7
    tones = np.array(tones)
    truth = rng.integers(len(tones), size=8192)
    frequency = np.r_[np.full(lead, tones[0]), np.repeat(tones[truth], period)]
    clean = np.exp(2j * np.pi / rate * np.cumsum(frequency))
    noise = (rng.normal(size=clean.size) + 1j * rng.normal(size=clean.size)) / np.sqrt(2)
    errors = []
    for snr in (6, 12, 24, np.inf):
        signal = clean + noise * 10 ** (-snr / 20)
        [(start, measured)] = discriminator_spans([(0, signal)], [], rate)
        phase, means, soft = recover(measured, period, tones)
        assert start + phase == lead
        labels = soft.argmin(axis=1)
        errors.append(np.count_nonzero(labels != truth))
        if np.isinf(snr):
            np.testing.assert_allclose(means, tones[truth], atol=1e-6)
    print(f"{len(tones)}-FSK at 6, 12, 24 dB and clean: {errors} / {truth.size}")
    assert errors[0] > errors[1] >= errors[2] == errors[3] == 0


def test_cli_tracks_gap_offsets_and_soft_symbols(tmp_path):
    rate = 48000
    tones = np.array([-4500, -1500, 1500, 4500])
    truth = np.tile([0, 3, 1, 2], 20)
    frequency = np.r_[np.zeros(5), np.repeat(tones[truth], 10)]
    burst = np.exp(2j * np.pi / rate * np.cumsum(frequency))
    radio = np.r_[burst, burst * np.exp(2j)]
    iq = tmp_path / "capture.iq"
    np.column_stack((radio.real, radio.imag)).astype("<f4").tofile(iq)
    sidecar = tmp_path / "capture.json"
    sidecar.write_text(json.dumps({
        "origin": "synthetic", "generator": "rectangular CPFSK", "seed": None,
        "channels": 1, "sample_count": radio.size, "sample_rate_hz": rate,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "discontinuities": [burst.size],
    }))
    output = tmp_path / "symbols.jsonl"
    subprocess.run([
        sys.executable, str(SCRIPTS / "b210_fsk.py"), str(iq), str(sidecar), str(output),
        "--symbol-rate", "4800", "--tones", "-4500", "-1500", "1500", "4500",
        "--block-size", "33",
    ], check=True)
    header, *spans = map(json.loads, output.read_text().splitlines())
    assert header["tones_hz"] == list(tones)
    assert [span["first_input_sample_index"] for span in spans] == [5, burst.size + 5]
    for span in spans:
        assert span["symbol_indices"] == list(truth)
        assert np.array(span["squared_distance_hz2"]).shape == (truth.size, tones.size)


@pytest.mark.parametrize("rate", [500000, 1000000, 2000000])
def test_fractional_period_at_native_c2c_rates(tmp_path, rate):
    from b210_fsk import decode

    rng = np.random.default_rng(173)
    tones = np.array([-4500, -1500, 1500, 4500])
    labels = rng.integers(tones.size, size=512)
    symbol_rate = 4800
    period = rate / symbol_rate
    lead = 17.25
    offset = 1740
    boundaries = lead + np.arange(labels.size + 1) * period
    integrated = np.r_[0.0, np.cumsum(tones[labels]) * period]
    n = np.arange(int(np.ceil(boundaries[-1])) + 1)
    cycles = (np.interp(n, boundaries, integrated)
              + np.minimum(n - lead, 0) * tones[0] + offset * n) / rate
    iq = tmp_path / "capture.iq"
    np.exp(2j * np.pi * cycles).astype("<c8").tofile(iq)
    metadata = {
        "origin": "synthetic", "generator": "fractional CPFSK edges", "seed": 173,
        "channels": 1, "sample_count": n.size, "sample_rate_hz": rate,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "discontinuities": [],
    }
    [result] = decode(iq, metadata, 0, symbol_rate, tones, 1009, carrier_offset=offset)
    assert result["samples_per_symbol"] == period
    # Phase intervals are indexed by their second IQ sample.
    assert result["first_input_sample_index"] == pytest.approx(lead + 1, abs=0.8)
    assert result["symbol_indices"] == labels[:len(result["symbol_indices"])].tolist()
    assert len(result["symbol_indices"]) >= len(labels) - 1


def test_cli_estimates_carrier_per_span_and_accepts_fixed_offset(tmp_path):
    rng = np.random.default_rng(419)
    rate, period = 96000, 20
    tones = np.array([-4500, -1500, 1500, 4500])
    labels = rng.integers(4, size=512)
    offsets = [7800, -6400]
    base = np.repeat(tones[labels], period)
    spans = [np.exp(2j * np.pi * np.r_[0, np.cumsum(base + offset)] / rate)
             for offset in offsets]
    iq = np.concatenate([*spans, np.ones_like(spans[0])])
    noise = (rng.normal(size=iq.size) + 1j * rng.normal(size=iq.size)) * 0.02
    path = tmp_path / "capture.iq"
    (iq + noise).astype("<c8").tofile(path)
    sidecar = tmp_path / "capture.json"
    sidecar.write_text(json.dumps({
        "origin": "synthetic", "generator": "offset burst fixture", "seed": 419,
        "channels": 1, "sample_count": iq.size, "sample_rate_hz": rate,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "discontinuities": [spans[0].size, spans[0].size * 2],
    }))
    common = [sys.executable, str(SCRIPTS / "b210_fsk.py"), str(path), str(sidecar)]
    fsk = ["--symbol-rate", "4800", "--tones", "-4500", "-1500", "1500", "4500"]
    output = tmp_path / "estimated.jsonl"
    subprocess.run([*common, str(output), *fsk, "--estimate-carrier-max-hz", "10000"], check=True)
    header, *results = map(json.loads, output.read_text().splitlines())
    assert header["carrier_search_max_hz"] == 10000
    assert len(results) == 2
    for result, expected in zip(results, offsets):
        assert result["carrier_offset_hz"] == pytest.approx(expected, abs=80)
        assert result["symbol_indices"] == labels.tolist()

    output = tmp_path / "known.jsonl"
    subprocess.run([*common, str(output), *fsk, "--carrier-offset", "7800"], check=True)
    header, first, *_ = map(json.loads, output.read_text().splitlines())
    assert header["carrier_offset_hz"] == 7800
    assert first["symbol_indices"] == labels.tolist()
