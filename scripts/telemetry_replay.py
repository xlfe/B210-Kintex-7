"""Replay offline SDR control, pre-DDC ADC, and GNSS/PPS event logs."""

import argparse
from dataclasses import dataclass, field
from functools import reduce
import json
from operator import xor
from pathlib import Path
import platform
import re

from offline_measure import fingerprint, save_json


@dataclass
class Controls:
    """Reference for atomic updates, with no assumptions about register addresses."""

    active: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)

    def update(self, event, defaults):
        match event["kind"]:
            case "stage":
                settings = event["settings"]
                if not isinstance(settings, dict) or not settings.keys() <= defaults.keys():
                    raise ValueError("Staged settings must be named controls from defaults")
                self.pending.update(settings)
            case "commit":
                self.active.update(self.pending)
                self.pending.clear()
            case "reset_controls":
                self.active = defaults.copy()
                self.pending.clear()
        return {"active": self.active.copy(), "pending": self.pending.copy()}


@dataclass
class AdcMonitor:
    peak: int = 0
    clipped_i: int = 0
    clipped_q: int = 0
    threshold_events: int = 0
    sticky_clip: bool = False
    sticky_threshold: bool = False

    def observe(self, i, q, bits, threshold, counter_max):
        minimum = -(1 << (bits - 1))
        maximum = -minimum - 1
        if any(type(sample) is not int or not minimum <= sample <= maximum for sample in (i, q)):
            raise ValueError("ADC sample is outside the declared signed code range")
        magnitude = max(abs(i), abs(q))
        clipped_i = i in (minimum, maximum)
        clipped_q = q in (minimum, maximum)
        threshold_hit = magnitude >= threshold
        self.peak = max(self.peak, magnitude)
        self.clipped_i = min(counter_max, self.clipped_i + clipped_i)
        self.clipped_q = min(counter_max, self.clipped_q + clipped_q)
        self.threshold_events = min(counter_max, self.threshold_events + threshold_hit)
        self.sticky_clip |= clipped_i or clipped_q
        self.sticky_threshold |= threshold_hit


@dataclass
class PulseSource:
    count: int = 0
    last_ns: int | None = None
    period_ns: int | None = None
    reacquisitions: int = 0

    def observe(self, now, max_age_ns):
        if self.last_ns is not None:
            self.period_ns = now - self.last_ns
            if self.period_ns <= 0:
                raise ValueError("Edges for the same PPS source must be strictly increasing")
            self.reacquisitions += self.period_ns > max_age_ns
        self.count += 1
        self.last_ns = now

    def status(self, now, max_age_ns):
        age = None if self.last_ns is None else now - self.last_ns
        return {
            "count": self.count, "age_ns": age, "period_ns": self.period_ns,
            "seen": age is not None, "live": age is not None and age <= max_age_ns,
            "reacquisitions": self.reacquisitions,
        }


def decode_nmea(line):
    match = re.fullmatch(r"\$([^$*\r\n]+)\*([0-9a-fA-F]{2})", line.rstrip("\r\n"))
    if match is None:
        return {"checksum_valid": False}
    body, checksum = match.groups()
    if not body.isascii() or reduce(xor, body.encode("ascii"), 0) != int(checksum, 16):
        return {"checksum_valid": False}
    fields = body.split(",")
    result = {"checksum_valid": True, "sentence_type": fields[0]}
    if fields[0].endswith("RMC") and len(fields) > 9:
        result.update(utc_time=fields[1], utc_date=fields[9], fix_status=fields[2])
    if fields[0].endswith("GGA") and len(fields) > 8:
        result.update(utc_time=fields[1], fix_quality=fields[6],
                      satellites=fields[7], hdop=fields[8])
    return result


def replay(events, settings):
    defaults = settings["control_defaults"]
    bits = settings["adc_bits"]
    width = settings["counter_bits"]
    threshold = settings["threshold"]
    max_age_ns = settings["pps_max_age_ns"]
    if not (bits >= 2 and width >= 1 and 1 <= threshold <= 1 << (bits - 1) and max_age_ns > 0):
        raise ValueError("Invalid ADC, counter, threshold or PPS age configuration")

    controls = Controls(active=defaults.copy())
    monitor = AdcMonitor()
    pulses = {name: PulseSource() for name in ("gnss", "external", "selected_output")}
    selected = None
    selection_changes = 0
    now = -1

    for event in events:
        timestamp = event["t_ns"]
        if type(timestamp) is not int or timestamp < 0 or timestamp < now:
            raise ValueError("Replay events must use non-decreasing integer nanoseconds")
        now = timestamp
        kind = event["kind"]
        result = {"t_ns": now, "kind": kind}
        match kind:
            case "stage" | "commit" | "reset_controls" | "read_controls":
                result.update(controls.update(event, defaults))
            case "adc":
                i, q = event["i"], event["q"]
                monitor.observe(i, q, bits, threshold, (1 << width) - 1)
                result.update(sample_out=[i, q], monitor=vars(monitor).copy())
            case "clear_monitor":
                monitor = AdcMonitor()
                result.update(monitor=vars(monitor).copy())
            case "nmea":
                result.update(decode_nmea(event["sentence"]))
            case "pps":
                pulses[event["source"]].observe(now, max_age_ns)
                result["source"] = event["source"]
            case "select_pps":
                source = event["source"]
                if source not in ("gnss", "external", None):
                    raise ValueError("PPS selection must be gnss, external or null")
                selection_changes += selected is not None and source != selected
                selected = source
            case "read_pps":
                pass
            case _:
                raise ValueError(f"Unknown replay event: {kind}")

        if kind in ("pps", "select_pps", "read_pps"):
            result.update(
                selected_source=selected, selection_changes=selection_changes,
                sources={name: pulse.status(now, max_age_ns) for name, pulse in pulses.items()},
            )
        yield result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events", type=Path, help="timestamped JSONL input")
    parser.add_argument("settings", type=Path, help="JSON replay configuration")
    parser.add_argument("output", type=Path, help="new output directory")
    args = parser.parse_args()
    settings = json.loads(args.settings.read_text())
    args.output.mkdir()
    with args.events.open() as incoming, (args.output / "results.jsonl").open("w") as outgoing:
        for result in replay((json.loads(line) for line in incoming if line.strip()), settings):
            outgoing.write(json.dumps(result, allow_nan=False) + "\n")
    save_json(args.output / "manifest.json", {
        "evidence": "Offline reference replay. No GNSS UTC-to-device-time alignment inferred.",
        "tools": {"python": platform.python_version()},
        "inputs": [fingerprint(path) for path in (args.events, args.settings)],
        "analysis_script": fingerprint(Path(__file__)),
        "settings": settings,
    })


if __name__ == "__main__":
    main()
