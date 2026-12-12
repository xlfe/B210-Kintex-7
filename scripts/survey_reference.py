"""Offline reference for settling-aware stitching of C2a reports."""

from dataclasses import dataclass
import math

import numpy as np

VALID_FRACTION = 0.42
BLEND_FRACTION = 0.05


@dataclass(frozen=True)
class TuneEpoch:
    tag: int
    rf_lo_hz: float
    first_stable_tick: int


def tune_centres(low_hz, high_hz, sample_rate, *, valid_fraction=VALID_FRACTION):
    """Divide the requested range into equally spaced overlapping tune steps."""
    if (not all(map(math.isfinite, (low_hz, high_hz, sample_rate, valid_fraction)))
            or high_hz <= low_hz or low_hz < 0 or sample_rate <= 0
            or not BLEND_FRACTION < valid_fraction < 0.5):
        raise ValueError("Invalid sweep bounds, sample rate or usable bandwidth")
    usable = (valid_fraction - BLEND_FRACTION) * sample_rate
    centre = (low_hz + high_hz) / 2
    if high_hz - low_hz <= 2 * usable:
        return [centre]
    start, end = low_hz + usable, high_hz - usable
    steps = math.ceil((end - start) / usable)
    return np.linspace(start, end, steps + 1).tolist()


def stitch(reports, epochs, frequency_hz, sample_rate, *, channel=0):
    """Blend mean power in linear units and retain the largest overlapping peak."""
    target = np.asarray(frequency_hz, dtype=float)
    if (not math.isfinite(sample_rate) or sample_rate <= 0 or target.ndim != 1
            or not np.all(np.isfinite(target)) or not np.all(np.diff(target) > 0)):
        raise ValueError("Invalid spectrum frequency grid")
    by_tag = {epoch.tag: epoch for epoch in epochs}
    if len(by_tag) != len(epochs) or any(
            not math.isfinite(epoch.rf_lo_hz) or not 0 <= epoch.first_stable_tick < 2**64
            for epoch in epochs):
        raise ValueError("Invalid tuning epochs")
    bins = 1024
    offsets = np.fft.fftshift(np.fft.fftfreq(bins, 1 / sample_rate))
    by_centre = {}
    seen = set()
    rejected = {"unknown_tag": 0, "settling": 0, "status": 0, "duplicate": 0}
    for report in reports:
        if report["channel"] != channel:
            continue
        tag = report["tag"]
        if tag not in by_tag:
            rejected["unknown_tag"] += 1
            continue
        elapsed = (report["tick"] - by_tag[tag].first_stable_tick) % 2**64
        if elapsed >= 2**63:
            rejected["settling"] += 1
            continue
        if report["flags"]:
            rejected["status"] += 1
            continue
        identity = (tag, report["sequence"])
        if identity in seen:
            rejected["duplicate"] += 1
            continue
        seen.add(identity)
        average_log2 = report["average_log2"]
        if type(average_log2) is not int or not 0 <= average_log2 <= 16:
            raise ValueError("Invalid report averaging length")
        frame_count = 1 << average_log2
        mean = np.asarray(report["mean_power"], dtype=float)
        peak = np.asarray(report["peak_power"], dtype=float)
        if (mean.shape != (bins,) or peak.shape != (bins,)
                or not np.all(np.isfinite(mean) & np.isfinite(peak))
                or np.any(mean < 0) or np.any(peak < mean)):
            raise ValueError("Invalid report bins")
        if tag in by_centre:
            power_sum, peak_hold, frames = by_centre[tag]
            by_centre[tag] = (
                power_sum + frame_count * mean, np.maximum(peak_hold, peak), frames + frame_count,
            )
        else:
            by_centre[tag] = (frame_count * mean, peak, frame_count)

    total = np.zeros(target.shape)
    weights = np.zeros(target.shape)
    peak_hold = np.full(target.shape, -np.inf)
    for tag, (power_sum, peaks, frames) in by_centre.items():
        lo = by_tag[tag].rf_lo_hz
        power = np.fft.fftshift(power_sum / frames)
        peak = np.fft.fftshift(peaks)
        edge = np.abs(target - lo) / sample_rate
        valid = edge < VALID_FRACTION
        taper = np.clip((VALID_FRACTION - edge[valid]) / BLEND_FRACTION, 0, 1)
        weight = 0.5 - 0.5 * np.cos(np.pi * taper)
        total[valid] += np.interp(target[valid], lo + offsets, power) * weight
        weights[valid] += weight
        nearest = np.rint((target[valid] - lo - offsets[0]) * bins / sample_rate).astype(int)
        peak_hold[valid] = np.maximum(peak_hold[valid], peak[nearest])

    has_data = weights > 0
    mean_power = np.divide(total, weights, out=np.full(target.shape, np.nan), where=has_data)
    peak_hold[~has_data] = np.nan
    return {
        "mean_power": mean_power, "peak_power": peak_hold, "covered": has_data,
        "accepted_reports": len(seen), "rejected_reports": rejected,
    }


def survey(low_hz, high_hz, sample_rate, frequency_hz, tune, collect, *, channel=0, first_tag=1):
    """Run one survey using a tuner that reports its measured stable tick.

    The tune callback returns the RF LO readback and the first stable
    device tick. The collect callback receives the tag and may return
    reports from before that tick, or from older tunes.
    """
    if channel not in (0, 1) or not 0 <= first_tag < 2**32:
        raise ValueError("Invalid channel or first tune tag")
    requested_centres = tune_centres(low_hz, high_hz, sample_rate)
    epochs = []
    reports = []
    for step, requested_hz in enumerate(requested_centres):
        tag = (first_tag + step) % 2**32
        actual_hz, first_stable_tick = tune(requested_hz)
        epochs.append(TuneEpoch(tag, actual_hz, first_stable_tick))
        reports.extend(collect(tag))
    return {
        **stitch(reports, epochs, frequency_hz, sample_rate, channel=channel),
        "requested_centres_hz": requested_centres,
        "epochs": epochs,
    }


def first_stable_tick(ticks, measured_hz, target_hz, tolerance_hz, consecutive):
    """Find the first tick of the final sustained in-tolerance RF window.

    Measure frequency with a reference signal. A UHD LO readback alone
    does not measure settling. Each frequency estimate must represent a
    window beginning at its corresponding radio tick.
    """
    if (not math.isfinite(target_hz) or not math.isfinite(tolerance_hz)
            or tolerance_hz <= 0 or type(consecutive) is not int or consecutive <= 0):
        raise ValueError("Invalid settling criterion")
    run = 0
    start = None
    previous = None
    for tick, hz in zip(ticks, measured_hz, strict=True):
        if (type(tick) is not int or not 0 <= tick < 2**64
                or (previous is not None and not 0 < (tick - previous) % 2**64 < 2**63)):
            raise ValueError("Radio ticks must advance in unsigned order")
        previous = tick
        if math.isfinite(hz) and abs(hz - target_hz) <= tolerance_hz:
            if run == 0:
                start = tick
            run += 1
        else:
            run = 0
            start = None
    return start if run >= consecutive else None
