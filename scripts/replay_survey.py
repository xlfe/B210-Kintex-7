"""Replay C2a capture JSON files into a C2b frequency and power table."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from survey_reference import TuneEpoch, stitch


def replay(manifest_path, output):
    manifest = json.loads(manifest_path.read_text())
    captures = manifest["captures"]
    if not captures:
        raise ValueError("Supply at least one capture")
    epochs = []
    reports = []
    settings = None
    for entry in captures:
        path = manifest_path.parent / entry["path"]
        capture = json.loads(path.read_text())
        current = tuple(capture[key] for key in (
            "serial", "fpga_build_id", "channel", "sample_rate_hz",
            "gain_db", "bandwidth_hz", "clock_source", "antenna", "window",
        ))
        if settings is None:
            settings = current
        if current != settings:
            raise ValueError(f"Inconsistent receiver settings in {path}")
        epochs.append(TuneEpoch(
            capture["tag"], capture["centre_frequency_hz"], entry["first_stable_tick"],
        ))
        reports.extend(capture["reports"])

    frequencies = np.linspace(manifest["low_hz"], manifest["high_hz"], manifest["points"])
    if frequencies.size < 2:
        raise ValueError("Supply at least two frequency points")
    result = stitch(reports, epochs, frequencies, settings[3], channel=settings[2])
    with output.open("x", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(("frequency_hz", "mean_power", "peak_power", "covered"))
        rows.writerows(zip(frequencies, result["mean_power"], result["peak_power"], result["covered"], strict=True))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path, help="new stitched CSV")
    args = parser.parse_args()
    try:
        result = replay(args.manifest, args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(f"Accepted {result['accepted_reports']} reports. Rejected: {result['rejected_reports']}")


if __name__ == "__main__":
    main()
