"""Estimate fractional clock error from contiguous GNSS PPS intervals."""

from collections import deque
from statistics import stdev
import time


def estimate_clock_error(counts, nominal_hz, *, pps_healthy, pps_edge_bound_ns):
    """Return an estimate and separate repeatability and endpoint error bounds.

    counts contains consecutive full one-second intervals from one clock
    domain. The PPS edge bound is supplied by the measurement setup.
    """
    counts = tuple(counts)
    if type(nominal_hz) is not int or nominal_hz <= 0:
        raise ValueError("nominal_hz must be a positive integer")
    if not 0 <= pps_edge_bound_ns < 1e9:
        raise ValueError("PPS edge bound must be in [0, 1e9) ns")
    if not pps_healthy or len(counts) < 2:
        return None
    if any(type(count) is not int or not nominal_hz // 2 < count < 3 * nominal_hz // 2
           for count in counts):
        raise ValueError("clock counts contain an invalid PPS interval")

    seconds = len(counts)
    deviation_ticks = sum(counts) - nominal_hz * seconds
    estimate = deviation_ticks * 1e9 / (nominal_hz * seconds)
    repeatability = stdev(counts) * 1e9 / nominal_hz
    # At most one clock of endpoint quantisation across contiguous
    # intervals. Bound the PPS timing of the two endpoints separately.
    count_bound = 1e9 / (nominal_hz * seconds)
    pps_bound = 2 * pps_edge_bound_ns / seconds
    return {
        "nominal_hz": nominal_hz,
        "intervals": seconds,
        "frequency_error_ppb": estimate,
        "one_second_repeatability_ppb": repeatability,
        "count_quantisation_bound_ppb": count_bound,
        "pps_endpoint_bound_ppb": pps_bound,
        "endpoint_error_bound_ppb": count_bound + pps_bound,
    }


REFERENCE_CLOCK_CAPABILITY = 1 << 8
REFERENCE_NOMINAL_HZ = 100_000_000
GENERATION_MASK = 0xFFFFFFFF


def read_clock_observations(registers, radio_nominal_hz):
    """Read two individually coherent, independently numbered observations."""
    for _ in range(4):
        status_before = registers.peek64(160)
        reference = registers.peek64(152)
        status_after = registers.peek64(160)
        radio_status_before = registers.peek64(96)
        radio = registers.peek64(48)
        age = registers.peek64(56)
        radio_status_after = registers.peek64(96)
        if (status_before == status_after and reference >> 32 == status_after >> 32
                and radio >> 32 == age >> 32 and radio_status_before == radio_status_after):
            break
    else:
        return None

    radio_period = radio & GENERATION_MASK
    radio_age = age & GENERATION_MASK
    radio_healthy = (bool(radio_status_after & 2)
                     and 7 * radio_nominal_hz <= 8 * radio_period <= 9 * radio_nominal_hz
                     and 2 * radio_age <= 3 * radio_nominal_hz)
    if not status_after & 1 or not radio_healthy:
        return None
    return {
        "reference": (reference >> 32, reference & GENERATION_MASK),
        "radio": (radio >> 32, radio_period),
    }


def collect_clock_counts(registers, radio_nominal_hz, intervals, timeout):
    """Return current contiguous windows or None when the deadline expires."""
    if intervals < 2:
        raise ValueError("at least two PPS intervals are required")
    windows = {name: deque(maxlen=intervals) for name in ("reference", "radio")}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        observations = read_clock_observations(registers, radio_nominal_hz)
        if observations is None:
            for window in windows.values():
                window.clear()
        else:
            for name, observation in observations.items():
                update_window(windows[name], observation)
            if all(len(window) == intervals for window in windows.values()):
                return {name: list(window) for name, window in windows.items()}
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
    return None


def update_window(window, observation):
    """Insert a new generation and discard the history after a gap or reset."""
    generation, _ = observation
    if window:
        if window[-1] == observation:
            return
        if generation != ((window[-1][0] + 1) & GENERATION_MASK):
            window.clear()
    window.append(observation)


def measure_device_clocks(registers, radio_nominal_hz, intervals, timeout, pps_edge_bound_ns):
    """Collect both domains and return the raw observations and estimates."""
    if (not isinstance(radio_nominal_hz, (int, float))
            or not 0 < radio_nominal_hz < 1e9 or int(radio_nominal_hz) != radio_nominal_hz):
        raise ValueError("expected a positive integer nominal radio clock rate")
    radio_nominal_hz = int(radio_nominal_hz)
    counts = collect_clock_counts(registers, radio_nominal_hz, intervals, timeout)
    return {
        "status": "ok" if counts else "no_contiguous_healthy_window",
        "pps_edge_bound_ns": pps_edge_bound_ns,
        "raw_counts": counts,
        "estimates": ({
            name: estimate_clock_error([ticks for _, ticks in counts[name]], rate,
                                       pps_healthy=True, pps_edge_bound_ns=pps_edge_bound_ns)
            for name, rate in (("reference", REFERENCE_NOMINAL_HZ), ("radio", radio_nominal_hz))
        } if counts else None),
    }
