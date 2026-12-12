from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from plot_spectrum import frequency_and_dbfs
from spectrum_reference import SpectrumFFT


def test_plot_uses_pre_ddc_centre_and_coherent_gain():
    fft = SpectrumFFT(8)
    full_scale = (1 << 17) * sum(fft.window) / (8 * 65536)
    mean = [0] * 8
    peak = [0] * 8
    mean[-1], peak[-1] = full_scale**2 / 4, full_scale**2
    frequency, gain, held = frequency_and_dbfs(
        {"mean_power": mean, "peak_power": peak}, 56e6, 100e6,
    )
    assert frequency.tolist() == [72e6, 79e6, 86e6, 93e6, 100e6, 107e6, 114e6, 121e6]
    assert np.argmax(held) == 3
    assert held[3] == 0
    assert np.isclose(gain[3], -6.020599913279624)
    assert gain[4] == -160
