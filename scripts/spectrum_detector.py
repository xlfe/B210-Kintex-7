"""Detect and track active signals in timestamped C2a spectrum reports."""

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path

import numpy as np

from offline_measure import save_json
from spectrum_transport import BINS


@dataclass(frozen=True)
class Signal:
    track: int
    first_tick: int
    frame_tick: int
    frame_ticks: int
    low_bin: int
    high_bin: int
    centre_hz: float
    bandwidth_hz: float
    peak_snr_db: float


class SignalDetector:
    def __init__(self, rf_lo_hz, sample_rate, *, enter_db=6, release_db=3, minimum_bins=2):
        if (not all(map(math.isfinite, (rf_lo_hz, sample_rate, enter_db, release_db)))
                or sample_rate <= 0 or not 0 < release_db < enter_db or minimum_bins < 1):
            raise ValueError("Invalid detector settings")
        self.offsets = np.fft.fftshift(np.fft.fftfreq(BINS, 1 / sample_rate))
        self.frequencies = rf_lo_hz + self.offsets
        self.usable = abs(self.offsets) < 0.42 * sample_rate
        self.bin_hz = sample_rate / BINS
        self.enter = 10 ** (enter_db / 10)
        self.release = 10 ** (release_db / 10)
        self.minimum_bins = minimum_bins
        self.active = np.zeros(BINS, dtype=bool)
        self.previous = None
        self.signals = []
        self.next_track = 0

    def push(self, report):
        tick = report["tick"]
        average = report["average_log2"]
        if type(average) is not int or not 0 <= average <= 16 or not 0 <= tick < 2**64:
            raise ValueError("Invalid report averaging or device timestamp")
        frame_ticks = BINS << average
        current = (report["tag"], report["channel"], report["sequence"], tick, frame_ticks, report["dropped"])
        contiguous = False
        if self.previous is not None:
            tag, channel, sequence, last_tick, previous_ticks, dropped = self.previous
            contiguous = (
                current[:2] == (tag, channel) and (sequence + 1) % 2**32 == report["sequence"]
                and (last_tick + previous_ticks) % 2**64 == tick and dropped == report["dropped"]
            )
        self.previous = current

        if not contiguous or report["flags"]:
            self.active[:] = False
            self.signals = []
        if report["flags"]:
            return []

        powers = np.fft.fftshift(np.asarray(report["mean_power"], dtype=float))
        if powers.shape != (BINS,) or not np.all(np.isfinite(powers) & (powers >= 0)):
            raise ValueError("Expected finite nonnegative C2a mean power bins")
        floor = np.median(powers[self.usable])
        if floor <= 0:
            self.active[:] = False
            self.signals = []
            return []

        mask = self.usable & (powers >= floor * np.where(self.active, self.release, self.enter))
        edges = np.flatnonzero(np.diff(mask, prepend=False, append=False))
        signals = []
        current_active = np.zeros(BINS, dtype=bool)
        unpaired = {signal.track: signal for signal in self.signals}
        for low, high in zip(edges[::2], edges[1::2], strict=True):
            if high - low < self.minimum_bins:
                continue
            current_active[low:high] = True
            candidates = [
                (min(high, old.high_bin) - max(low, old.low_bin), old.track)
                for old in unpaired.values() if low < old.high_bin and old.low_bin < high
            ]
            if candidates:
                _, track = max(candidates)
                first_tick = unpaired.pop(track).first_tick
            else:
                track, first_tick = self.next_track, tick
                self.next_track += 1
            weights = powers[low:high] - floor
            signals.append(Signal(
                track, first_tick, tick, frame_ticks, int(low), int(high),
                float(np.average(self.frequencies[low:high], weights=weights)),
                (high - low) * self.bin_hz, float(10 * np.log10(powers[low:high].max() / floor)),
            ))
        self.active = current_active
        self.signals = signals
        return signals

    def frame(self, report):
        return {
            "tick": report["tick"], "sequence": report["sequence"], "flags": report["flags"],
            "signals": [asdict(signal) for signal in self.push(report)],
        }


def replay(capture):
    detector = SignalDetector(capture["centre_frequency_hz"], capture["sample_rate_hz"])
    return {
        "rf_lo_hz": capture["centre_frequency_hz"], "sample_rate_hz": capture["sample_rate_hz"],
        **{key: capture[key] for key in ("joint_capture_id", "tick_domain") if key in capture},
        "frames": [detector.frame(report) for report in capture["reports"]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="C2a spectrum capture JSON")
    parser.add_argument("output", type=Path, help="new detector JSON")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists")
    save_json(args.output, replay(json.loads(args.capture.read_text())))


if __name__ == "__main__":
    main()
