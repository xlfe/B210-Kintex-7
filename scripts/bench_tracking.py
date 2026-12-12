#!/usr/bin/env python3
"""Measure through-normalised transmission from stepped tone captures."""

import argparse
import json
import math
from pathlib import Path
import statistics

from offline_measure import fingerprint, save_json
from receiver_measure import CONDITIONS, check_conditions, load_metadata, tone_amplitude


MATCH = (*CONDITIONS, "fpga_sha256", "uhd_version", "sample_count",
         "device_channels", "rx_channel_settings", "fx3_requested_sha256")
TX_MATCH = (
    "fpga_sha256", "uhd_version", "device_serial", "device_channel",
    "sample_rate_hz", "centre_frequency_hz", "gain_db", "clock_source",
    "time_source", "host_samples_accepted",
)


def transmitter_settings(path):
    tx = json.loads(path.read_text())
    settings = {key: tx[key] for key in TX_MATCH}
    expected = tx["requested_sample_count"]
    if type(expected) is not int or expected <= 0 or settings["host_samples_accepted"] != expected:
        raise ValueError(f"Complete TX host transfer required: {path}")
    sha = tx["stimulus"]["sha256"]
    if len(sha) != 64 or any(digit not in "0123456789abcdef" for digit in sha):
        raise ValueError(f"Invalid TX stimulus hash: {path}")
    settings["stimulus_sha256"] = sha
    settings["fx3_requested_sha256"] = tx.get("fx3_requested_sha256")
    return settings


def measure(spec_path, channel):
    spec = json.loads(spec_path.read_text())
    inputs = {spec_path: fingerprint(spec_path)}
    points = {}

    def load(pair):
        iq, sidecar = (spec_path.parent / name for name in pair)
        for path in (iq, sidecar):
            if path not in inputs:
                inputs[path] = fingerprint(path)
        return iq, load_metadata(sidecar)

    for run in spec["runs"]:
        offset = run["tone_offset_hz"]
        through_iq, through = load(run["through"])
        dut_iq, dut = load(run["dut"])
        check_conditions(through, dut, MATCH)
        tx_fields = {"through_tx", "dut_tx"}
        tx_settings = None
        if tx_fields.intersection(run) or through["origin"] == "hardware":
            if not tx_fields.issubset(run):
                raise ValueError("Provide both through_tx and dut_tx sidecars")
            through_tx, dut_tx = (spec_path.parent / run[key] for key in ("through_tx", "dut_tx"))
            for path in (through_tx, dut_tx):
                if path not in inputs:
                    inputs[path] = fingerprint(path)
            tx_settings = transmitter_settings(through_tx)
            check_conditions(tx_settings, transmitter_settings(dut_tx),
                             (*TX_MATCH, "stimulus_sha256", "fx3_requested_sha256"))
        centre = through["centre_frequency_hz"]
        frequency = centre + offset
        if not math.isfinite(frequency) or frequency <= 0:
            raise ValueError("RF frequency must be finite and positive")
        a = tone_amplitude(through_iq, through, channel, offset)
        b = tone_amplitude(dut_iq, dut, channel, offset)

        floor = None
        if "noise" in run:
            noise_iq, noise = load(run["noise"])
            check_conditions(through, noise, tuple(key for key in MATCH if key != "stimulus_id"))
            floor = tone_amplitude(noise_iq, noise, channel, offset)
        elif through["origin"] == "hardware":
            raise ValueError("A generator-off capture is required for hardware measurements")
        threshold = math.sqrt(10) * (floor or 0)
        response = 20 * math.log10(b / a) if min(a, b) > 0 and min(a, b) >= threshold else None

        point = points.setdefault(frequency, {
            "settings": through, "offset": offset, "tx": tx_settings, "runs": [],
        })
        check_conditions(point["settings"], through, MATCH)
        if tx_settings != point["tx"]:
            raise ValueError("Repeated frequency uses different transmitter settings")
        if offset != point["offset"]:
            raise ValueError("Repeated frequency uses a different tone offset")
        point["runs"].append({
            "through_iq": str(through_iq), "dut_iq": str(dut_iq),
            "through_amplitude_fs": a, "dut_amplitude_fs": b,
            "generator_off_amplitude_fs": floor,
            "response_db": response,
        })

    if not points:
        raise ValueError("Supply at least one matched through and DUT pair")
    result = []
    for frequency, point in sorted(points.items()):
        values = [run["response_db"] for run in point["runs"] if run["response_db"] is not None]
        result.append({
            "frequency_hz": frequency, "tone_offset_hz": point["offset"],
            "receiver_settings": {key: point["settings"].get(key) for key in MATCH},
            "transmitter_settings": point["tx"],
            "runs": point["runs"], "resolved_runs": len(values),
            "mean_response_db": statistics.mean(values) if values else None,
            "repeatability_stddev_db": statistics.stdev(values) if len(values) > 1 else None,
        })
    return {"channel": channel, "points": result, "inputs": list(inputs.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path, help="New result directory")
    parser.add_argument("--channel", type=int, default=0)
    args = parser.parse_args()
    try:
        result = measure(args.spec, args.channel)
        args.output.mkdir()
        save_json(args.output / "tracking.json", result)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
