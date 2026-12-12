"""Fixed-point reference for independently tuned C2c receivers."""

from dataclasses import dataclass
from functools import lru_cache
import math

import numpy as np
from scipy.signal import firwin, kaiserord, upfirdn

RADIO_RATE = 56_000_000
DECIMATIONS = (28, 56, 112)
PHASE_MODULUS = 2**32
COEFFICIENT_SCALE = 2**22
MIXER_SCALE = 2**17
MAX_CHANNELS = 8


@dataclass(frozen=True)
class Receiver:
    offset_hz: float
    decimation: int

    def __post_init__(self):
        if (self.decimation not in DECIMATIONS or not math.isfinite(self.offset_hz)
                or abs(self.offset_hz) + self.output_rate / 2 > RADIO_RATE / 2):
            raise ValueError("Receiver passband must fit the radio span at a supported decimation")

    @property
    def output_rate(self):
        return RADIO_RATE / self.decimation

    @property
    def phase_step(self):
        return round(self.offset_hz * PHASE_MODULUS / RADIO_RATE)

    @property
    def actual_offset_hz(self):
        return self.phase_step * RADIO_RATE / PHASE_MODULUS


@lru_cache(maxsize=len(DECIMATIONS))
def coefficients(decimation):
    """Return symmetric quantised taps with exactly unity DC gain."""
    if decimation not in DECIMATIONS:
        raise ValueError("Unsupported decimation")
    rate = RADIO_RATE / decimation
    passband, stopband = 0.18 * rate, 0.50 * rate
    count, beta = kaiserord(76, (stopband - passband) / (RADIO_RATE / 2))
    delay = math.ceil((count - 1) / (2 * decimation)) * decimation
    taps = firwin(2 * delay + 1, (passband + stopband) / 2,
                  window=("kaiser", beta), fs=RADIO_RATE)
    words = np.rint(taps * COEFFICIENT_SCALE).astype(np.int64)
    words[delay] += COEFFICIENT_SCALE - int(words.sum())
    words.setflags(write=False)
    return words


def channelise(iq, receivers, *, first_radio_tick=0):
    """Return independent, settled complex streams and their aperture timestamps."""
    if not 1 <= len(receivers) <= MAX_CHANNELS or not 0 <= first_radio_tick < 2**64:
        raise ValueError("Supply one to eight receivers and an unsigned radio tick")
    iq = np.asarray(iq)
    if (iq.ndim != 2 or iq.shape[1] != 2 or not len(iq)
            or not np.issubdtype(iq.dtype, np.integer) or np.any((iq < -2048) | (iq > 2047))):
        raise ValueError("Expected nonempty signed 12-bit IQ pairs")
    sample_ticks = np.arange(len(iq), dtype=np.uint64) + np.uint64(first_radio_tick)
    carrier = iq[:, 0] + 1j * iq[:, 1]
    outputs = []
    for receiver in receivers:
        step = np.uint64(receiver.phase_step % PHASE_MODULUS)
        phase = (sample_ticks * step) % np.uint64(PHASE_MODULUS)
        nco_index = phase >> np.uint64(20)
        nco = np.exp(-2j * np.pi * nco_index / 4096)
        nco = np.rint(nco.real * MIXER_SCALE) + 1j * np.rint(nco.imag * MIXER_SCALE)
        mixed = carrier * nco
        taps = coefficients(receiver.decimation)
        first = len(taps) - 1
        stop = (len(iq) - 1) // receiver.decimation + 1
        start = first // receiver.decimation
        filtered = upfirdn(taps, mixed, down=receiver.decimation)[start:stop]
        scaled = filtered / (COEFFICIENT_SCALE * MIXER_SCALE)
        delay = first // 2
        outputs.append({
            "samples": np.rint(scaled.real) + 1j * np.rint(scaled.imag),
            "ticks": sample_ticks[first::receiver.decimation] - np.uint64(delay),
            "group_delay_radio_ticks": delay,
        })
    return outputs
