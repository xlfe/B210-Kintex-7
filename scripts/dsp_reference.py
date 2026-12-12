"""Independent integer and frequency-response models for CIC experiments."""

import numpy as np
from scipy.signal import freqz


def signed_wrap(value, bits):
    halfway = 1 << (bits - 1)
    return (value + halfway) % (2 * halfway) - halfway


def vendor_cic_width_reduce(value, rate, bits=24):
    """Model the four-stage vendor RX shifter over its supported rate range."""
    if not 1 <= rate <= 128:
        raise ValueError("Vendor CIC shifter supports rates 1–128")
    shift = (rate**4 - 1).bit_length()
    return signed_wrap(value >> shift, bits)


def round_nearest_even_saturate(value, shift, bits):
    """Round signed integers using ties to even, then clamp to the output range."""
    scale = 1 << shift
    rounded, remainder = divmod(value, scale)
    if 2 * remainder > scale or (2 * remainder == scale and rounded % 2):
        rounded += 1
    limit = 1 << (bits - 1)
    return max(-limit, min(limit - 1, rounded))


def cic_fir_response(frequency, rate, stages=4, taps=None):
    """Evaluate a DC-normalised CIC and optional FIR at output Fs units."""
    if not 1 <= rate <= 255:
        raise ValueError("Decimation rate must be 1–255")
    frequency = np.asarray(frequency, dtype=float)
    cic = (np.sinc(frequency) / np.sinc(frequency / rate)) ** stages
    if rate == 1 or taps is None:
        return cic
    _, fir = freqz(taps, worN=2 * np.pi * frequency)
    return cic * fir


def cic_boxcar(samples, rate, stages=4):
    """Return the finite-prefix output of a cascade of unit-weight boxcars."""
    for _ in range(stages):
        running = 0
        filtered = []
        for index, sample in enumerate(samples):
            running += sample
            if index >= rate:
                running -= samples[index - rate]
            filtered.append(running)
        samples = filtered
    return samples


def vendor_cic_stream(samples, rate, direction, bits, *, rx_round=False, tx_round=False):
    """Model registered CIC outputs for a fresh run with no fast-clock stalls.

    The slow strobe occurs on the last fast edge of each rate interval.
    Use the direct FIR form as the oracle, independent of the RTL's
    integrator and differentiator feedback states.
    """
    if not 1 <= rate <= 128:
        raise ValueError("Vendor CIC supports rates 1–128")
    delay = 4 * rate + 4
    if direction == "rx":
        filtered = cic_boxcar(samples, rate)
        shift = (rate**4 - 1).bit_length()
    elif direction == "tx":
        upsampled = [
            sample if (index + 1) % rate == 0 else 0
            for index, sample in enumerate(samples)
        ]
        filtered = cic_boxcar(upsampled, rate)
        shift = (rate**3 - 1).bit_length()
    else:
        raise ValueError("CIC direction must be rx or tx")
    if direction == "tx":
        return [(round_nearest_even_saturate(value, shift, bits) if tx_round
                 else signed_wrap(value >> shift, bits))
                for value in ([0] * delay + filtered)[:len(samples)]]

    output = []
    held = 0
    for index in range(len(samples)):
        # The comb only updates at the slow strobe. The final register
        # exposes that result on the next fast-clock edge.
        if index % rate == 0 and index > delay:
            value = filtered[index - delay - 1]
            held = (round_nearest_even_saturate(value, shift, bits) if rx_round
                    else signed_wrap(value >> shift, bits))
        output.append(held)
    return output
