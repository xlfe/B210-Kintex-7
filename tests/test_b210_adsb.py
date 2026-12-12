import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from b210_adsb import detect


def frame(bits, half_chip):
    preamble = [1, 0, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0]
    ppm = np.column_stack((bits, 1 - bits)).ravel()
    return np.repeat(np.r_[preamble, ppm], half_chip) * np.exp(0.9j)


@pytest.mark.parametrize("half_chip", [2, 4, 8])
def test_timing_and_payload(half_chip):
    rng = np.random.default_rng(8172)
    bits = rng.integers(2, size=112)
    signal = np.r_[np.zeros(17), frame(bits, half_chip)]
    first, ratio, soft = next(detect(signal, half_chip, 2))
    assert first == 17
    assert np.isfinite(ratio)
    np.testing.assert_array_equal(soft > 0, bits)


def test_seeded_noise_sweep():
    rng = np.random.default_rng(1090)
    bits = rng.integers(2, size=112)
    signal = np.r_[np.zeros(23), frame(bits, 4), np.zeros(128)]
    results = []
    for snr in (3, 9, 15):
        found = false = errors = 0
        for _ in range(100):
            noise = (rng.normal(size=signal.size) + 1j * rng.normal(size=signal.size)) / np.sqrt(2)
            noise *= 10 ** (-snr / 20)
            candidates = list(detect(signal + noise, 4, 2))
            matched = [(index, soft) for index, _, soft in candidates if abs(index - 23) <= 1]
            found += bool(matched)
            false += len(candidates) - len(matched)
            if matched:
                errors += np.count_nonzero((matched[0][1] > 0) != bits)
        results.append((found, false, errors))
    print("3, 9, 15 dB (found of 100, false, bit errors):", results)
    assert results[0][0] < results[1][0] <= results[2][0]
    assert results[2] == (100, 0, 0)


def test_cli_reads_across_blocks_but_not_capture_gaps(tmp_path):
    bits = np.tile([1, 0], 56)
    burst = frame(bits, 4)
    broken_at = 11
    signal = np.r_[burst[:broken_at], burst[broken_at:], np.zeros(37), burst]
    path = tmp_path / "capture.iq"
    np.column_stack((signal.real, signal.imag)).astype("<f4").tofile(path)
    sidecar = tmp_path / "capture.json"
    sidecar.write_text(json.dumps({
        "origin": "synthetic", "generator": "Mode S pulse positions", "seed": None,
        "channels": 1, "sample_count": signal.size, "sample_rate_hz": 8000000,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "discontinuities": [broken_at],
    }))
    output = tmp_path / "mode-s.jsonl"
    subprocess.run([sys.executable, str(SCRIPTS / "b210_adsb.py"), str(path), str(sidecar),
                    str(output), "--block-size", "13"], check=True)
    _, candidate = map(json.loads, output.read_text().splitlines())
    assert candidate["first_input_sample_index"] == burst.size + 37
    np.testing.assert_array_equal(np.array(candidate["ppm_power_differences"]) > 0, bits)


def test_extended_squitters_cli_rejects_bad_parity(tmp_path):
    from b210_adsb import extended_squitters

    message = "8D40621D58C382D690C8AC2863A7"
    bits = np.unpackbits(np.frombuffer(bytes.fromhex(message), dtype=np.uint8))
    clean = frame(bits, 4)
    bad = bits.copy()
    bad[70] ^= 1
    signal = np.r_[frame(bad, 4), np.zeros(37), clean, np.zeros(29), clean[:400]]
    assert [index for index, _, _ in detect(signal, 4, 2)] == [
        0, clean.size + 37, 2 * clean.size + 66,
    ]
    path = tmp_path / "capture.iq"
    np.column_stack((signal.real, signal.imag)).astype("<f4").tofile(path)
    sidecar = tmp_path / "capture.json"
    sidecar.write_text(json.dumps({
        "origin": "synthetic", "generator": "Mode S parity fixture", "seed": None,
        "channels": 1, "sample_count": signal.size, "sample_rate_hz": 8000000,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "discontinuities": [],
    }))
    output = tmp_path / "frames.jsonl"
    subprocess.run([sys.executable, str(SCRIPTS / "b210_adsb.py"), str(path), str(sidecar),
                    str(output), "--extended-squitters"], check=True)
    header, decoded = map(json.loads, output.read_text().splitlines())
    assert header["extended_squitters_only"]
    assert decoded["frame_hex"] == message
    assert decoded["first_input_sample_index"] == clean.size + 37
    assert decoded["downlink_format"] == 17

    # An exactly tied pulse pair has no hard decision, even on a zero bit.
    soft = 2 * bits.astype(int) - 1
    soft[np.flatnonzero(bits == 0)[0]] = 0
    assert list(extended_squitters([{"ppm_power_differences": soft.tolist()}])) == []
