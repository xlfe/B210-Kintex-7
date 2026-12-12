from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from spectrum_reference import Frame, SpectrumAccumulator, SpectrumFFT


@pytest.mark.parametrize("tone_bin", [0, 117, -143])
def test_fft_signed_bin_and_coherent_gain(tone_bin):
    fft = SpectrumFFT()
    phase = 2 * np.pi * tone_bin * np.arange(fft.size) / fft.size
    i = np.rint(1000 * np.cos(phase)).astype(int)
    q = np.rint(1000 * np.sin(phase)).astype(int)
    samples = list(zip(i, q, strict=True))
    frame = fft.frame(samples, tick=123, tag=1)
    assert np.argmax(frame.power) == tone_bin % fft.size
    assert not frame.adc_at_rail and not frame.arithmetic_overflow
    expected_power = abs(np.fft.fft((i + 1j * q) * np.asarray(fft.window)) /
                         fft.size / (1 << 10)) ** 2
    assert abs(frame.power[tone_bin % fft.size] - expected_power[tone_bin % fft.size]) < 100_000
    assert all(abs(a-b) < 100_000 for a, b in zip(frame.power, expected_power, strict=True))


def test_single_sample_at_boundary_reaches_peak_hold():
    fft = SpectrumFFT()
    accumulator = SpectrumAccumulator(2)
    silence = [(0, 0)] * fft.size
    impulse = [(2047, 0), *silence[1:]]
    first = fft.frame(impulse, tick=100, tag=7)
    assert first.adc_at_rail and not first.arithmetic_overflow
    assert accumulator.push(first) is None
    report = accumulator.push(fft.frame(silence, tick=100 + fft.size, tag=7))
    assert report["tick"] == 100 and report["tag"] == 7
    assert report["peak_power"] == first.power
    assert min(report["peak_power"]) > 0
    assert all(m == round(p / 2) for m, p in zip(report["mean_power"], first.power, strict=True))


def test_accumulation_restarts_when_tag_or_ticks_change():
    accumulator = SpectrumAccumulator(2, bins=2)
    assert accumulator.push(Frame(10, 1, (3, 9), False, False)) is None
    assert accumulator.push(Frame(12, 2, (4, 9), True, False)) is None
    assert accumulator.push(Frame((1 << 64) - 2, 2, (5, 3), False, False)) is None
    report = accumulator.push(Frame(0, 2, (4, 2), False, True))
    assert report["discarded_partial_frames"] == 2
    assert report["mean_power"] == (4, 2)
    assert report["peak_power"] == (5, 3)
    assert report["adc_at_rail"] and not report["arithmetic_overflow"]



def test_four_point_transform_exact_complex_ordering():
    # These four input codes become [0, 864+1728j, 1600, -864j]
    # after the Q16 periodic window and the six-bit input shift.
    fft = SpectrumFFT(4)
    frame = fft.frame([(0, 0), (25, 50), (25, 0), (0, -25)], tick=0, tag=0)
    # The exact /4 DFT is [616+216j, 248-216j, 184-216j, -1048+216j].
    assert frame.power == tuple(i*i + q*q for i, q in ((616, 216), (248, -216), (184, -216), (-1048, 216)))
