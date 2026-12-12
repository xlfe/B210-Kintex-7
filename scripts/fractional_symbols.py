"""Acquire fractional symbol timing for a rectangular matched filter."""

import numpy as np


def symbol_integrator(samples):
    axis = np.arange(samples.size + 1)
    integral = np.r_[0, np.cumsum(samples)]

    def integrate(starts, period):
        before = np.interp(starts, axis, integral)
        after = np.interp(starts + period, axis, integral)
        return (after - before) / period

    return integrate


def acquire(samples, period, cost):
    """Return the best phase and contiguous symbol means, or None."""
    count = int(samples.size // period)
    if count < 5:
        return None
    integrate = symbol_integrator(samples)
    trials = np.arange(min(count - 1, 256)) * period

    def best(phases):
        costs = [cost(integrate(phase + trials, period)) for phase in phases]
        return float(phases[np.argmin(costs)])

    coarse_step = period / 32
    coarse = best(np.arange(32) * coarse_step)
    phase = best((coarse + np.linspace(-coarse_step, coarse_step, 33)) % period)
    return phase, integrate(phase + period * np.arange(int((samples.size - phase) // period)), period)


def acquire_clock(samples, nominal_period, bound_ppm, cost):
    """Fit one constant symbol period and phase across an uninterrupted burst."""
    limit = nominal_period * bound_ppm * 1e-6
    lower, upper = nominal_period - limit, nominal_period + limit
    if lower < 2:
        raise ValueError("Symbol clock bound must allow at least two IQ samples per symbol")
    count = int(samples.size // upper) - 1
    if count < 4:
        return None
    integrate = symbol_integrator(samples)
    # Use distributed windows so candidate period errors accumulate over the
    # whole burst. Give every candidate the same number of windows.
    probe = np.linspace(0, count - 1, min(count, 128), dtype=int)
    steps = max(16, int(np.ceil(32 * count * limit / nominal_period)))
    if steps > 1024:
        raise ValueError("Symbol clock search is too wide for this span; use a shorter burst or narrower bound")

    def best(periods, fractions):
        winner = (np.inf, 0.0, nominal_period)
        for period in periods:
            for fraction in fractions:
                means = integrate((probe + fraction) * period, period)
                value = cost(means)
                if value < winner[0]:
                    winner = (value, fraction, period)
        return winner[1:]

    fractions = np.arange(32) / 32
    periods = np.linspace(lower, upper, steps + 1)
    fraction, period = best(periods, fractions)
    step = (upper - lower) / steps
    refined = np.linspace(max(lower, period - step), min(upper, period + step), 17)
    fraction, period = best(refined, (fraction + np.linspace(-1 / 32, 1 / 32, 17)) % 1)
    phase = fraction * period
    means = integrate(phase + period * np.arange(int((samples.size - phase) // period)), period)
    return phase, period, means
