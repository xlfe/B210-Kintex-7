"""Fixed-point spectrum oracle for the passive B210 pre-DDC tap."""

from dataclasses import dataclass
from math import cos, pi, sin
from operator import index

ADC_BITS = 12
SAMPLE_SHIFT = 6
DATA_BITS = 19
COEFF_FRACTION_BITS = 16
FRAME_SIZE = 1024


def _round_shift(code, shift):
    quotient, remainder = divmod(code, 1 << shift)
    midpoint = 1 << (shift - 1)
    return quotient + (remainder > midpoint or (remainder == midpoint and quotient & 1))


def _window(size):
    # A periodic Hamming window gives nonzero weight even to a burst at
    # a frame boundary. The FFT accepts every input sample once.
    scale = 1 << COEFF_FRACTION_BITS
    return [round(scale * (0.54 - 0.46 * cos(2 * pi * n / size))) for n in range(size)]


@dataclass(frozen=True)
class Frame:
    tick: int
    tag: int
    power: tuple[int, ...]
    arithmetic_overflow: bool
    adc_at_rail: bool


class SpectrumFFT:
    def __init__(self, size=FRAME_SIZE):
        if not 2 <= size <= FRAME_SIZE or size & (size - 1):
            raise ValueError("FFT size must be a power of two from 2 to 1024")
        bits = size.bit_length() - 1
        self.size = size
        self.window = _window(size)
        self.order = [int(f"{i:0{bits}b}"[::-1], 2) for i in range(size)]
        scale = 1 << COEFF_FRACTION_BITS
        self.twiddles = [(round(scale * cos(-2 * pi * i / size)),
                          round(scale * sin(-2 * pi * i / size))) for i in range(size // 2)]

    def frame(self, samples, *, tick, tag):
        if len(samples) != self.size or not 0 <= tick < 1 << 64 or not 0 <= tag < 1 << 32:
            raise ValueError("Invalid frame length, tick or tag")
        limit = 1 << (ADC_BITS - 1)
        adc_at_rail = False
        values = []
        for sample_index in self.order:
            i, q = map(index, samples[sample_index])
            if not (-limit <= i < limit and -limit <= q < limit):
                raise ValueError("Input components must be signed 12-bit ADC codes")
            adc_at_rail |= i in (-limit, limit - 1) or q in (-limit, limit - 1)
            weight = self.window[sample_index]
            values.append((_round_shift((i << SAMPLE_SHIFT) * weight, COEFF_FRACTION_BITS),
                           _round_shift((q << SAMPLE_SHIFT) * weight, COEFF_FRACTION_BITS)))

        overflow = False
        span = 2
        data_limit = 1 << (DATA_BITS - 1)
        while span <= self.size:
            half = span // 2
            stride = self.size // span
            for start in range(0, self.size, span):
                for n in range(half):
                    left, right = start + n, start + n + half
                    ai, aq = values[left]
                    bi, bq = values[right]
                    wi, wq = self.twiddles[n * stride]
                    # Keep the wide products until the final factor of two.
                    prod_i, prod_q = bi * wi - bq * wq, bi * wq + bq * wi
                    scaled_i, scaled_q = ai << COEFF_FRACTION_BITS, aq << COEFF_FRACTION_BITS
                    for address, sign in ((left, 1), (right, -1)):
                        ri = _round_shift(scaled_i + sign * prod_i, COEFF_FRACTION_BITS + 1)
                        rq = _round_shift(scaled_q + sign * prod_q, COEFF_FRACTION_BITS + 1)
                        overflow |= not (-data_limit <= ri < data_limit and -data_limit <= rq < data_limit)
                        values[address] = (max(-data_limit, min(data_limit - 1, ri)),
                                           max(-data_limit, min(data_limit - 1, rq)))
            span *= 2
        return Frame(tick, tag, tuple(i*i + q*q for i, q in values), overflow, adc_at_rail)


class SpectrumAccumulator:
    """Group contiguous frames from one tune epoch and retain per-bin peaks."""

    def __init__(self, frames_per_report, bins=FRAME_SIZE):
        if not 1 <= frames_per_report <= 65536 or frames_per_report & (frames_per_report - 1):
            raise ValueError("Average length must be a power of two from 1 to 65536")
        if not 2 <= bins <= FRAME_SIZE or bins & (bins - 1):
            raise ValueError("Bin count must be a power of two from 2 to 1024")
        self.frames_per_report = frames_per_report
        self.bins = bins
        self.discarded_partial_frames = 0
        self._clear()

    def _clear(self):
        self.count = 0
        self.total = [0] * self.bins
        self.peak = [0] * self.bins
        self.adc_at_rail = False
        self.arithmetic_overflow = False

    def push(self, frame):
        if len(frame.power) != self.bins:
            raise ValueError("Frame has incorrect bin count")
        if self.count and (self.tag != frame.tag or self.next_tick != frame.tick):
            self.discarded_partial_frames += self.count
            self._clear()
        if not self.count:
            self.tag = frame.tag
            self.first_tick = frame.tick
        self.next_tick = (frame.tick + self.bins) % (1 << 64)
        for k, value in enumerate(frame.power):
            self.total[k] += value
            self.peak[k] = max(self.peak[k], value)
        self.adc_at_rail |= frame.adc_at_rail
        self.arithmetic_overflow |= frame.arithmetic_overflow
        self.count += 1
        if self.count < self.frames_per_report:
            return None
        shift = self.frames_per_report.bit_length() - 1
        result = {
            "tick": self.first_tick, "tag": self.tag, "frames": self.count,
            "mean_power": tuple(_round_shift(value, shift) if shift else value for value in self.total),
            "peak_power": tuple(self.peak), "adc_at_rail": self.adc_at_rail,
            "arithmetic_overflow": self.arithmetic_overflow,
            "discarded_partial_frames": self.discarded_partial_frames,
        }
        self._clear()
        return result
