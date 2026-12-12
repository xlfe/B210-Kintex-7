#!/usr/bin/env python3
"""Measure calibrated reflection or transmission from coherent two-channel IQ."""

import argparse
import json
import math
from pathlib import Path

import numpy as np

from bench_tracking import MATCH
from offline_measure import fingerprint, save_json
from receiver_measure import check_conditions, load_metadata, tone_phasor


STANDARDS = {"open": 1, "short": -1, "load": 0}


def calibrate(measured, dut, coefficients=None):
    gamma = np.asarray(list(STANDARDS.values()) if coefficients is None else coefficients)
    measured = np.asarray(measured, dtype=complex)
    # Measured ratio m = (a + b*gamma) / (1 + c*gamma).
    matrix = np.column_stack((np.ones(3), gamma, -gamma * measured))
    if np.linalg.cond(matrix) > 1e8:
        raise ValueError("Open, short and load do not yield a well-conditioned calibration")
    a, b, c = np.linalg.solve(matrix, measured)
    denominator = b - c * dut
    if abs(denominator) <= 1e-12 * max(1, abs(b), abs(c * dut)):
        raise ValueError("DUT measurement is too close to a calibration pole")
    return (dut - a) / denominator


def complex_pair(pair):
    real, imag = pair
    value = complex(real, imag)
    if not math.isfinite(value.real) or not math.isfinite(value.imag):
        raise ValueError("Calibration coefficients must be finite")
    return value


def serialize(value):
    return [value.real, value.imag]


def measure(spec_path, reference_channel, reflected_channel, min_reference, *, transmission=False):
    if reference_channel == reflected_channel:
        raise ValueError("Use distinct coherent reference and measurement channels")
    if not math.isfinite(min_reference) or min_reference <= 0:
        raise ValueError("Minimum reference amplitude must be finite and positive")
    spec = json.loads(spec_path.read_text())
    inputs = {spec_path: fingerprint(spec_path)}
    points = {}
    standards = ("through",) if transmission else tuple(STANDARDS)
    for point in spec["points"]:
        offset = point["tone_offset_hz"]
        baseline = None
        ratios = {}
        for name in (*standards, "dut"):
            iq, sidecar = (spec_path.parent / path for path in point[name])
            for path in (iq, sidecar):
                if path not in inputs:
                    inputs[path] = fingerprint(path)
            metadata = load_metadata(sidecar)
            if baseline is None:
                baseline = metadata
            check_conditions(baseline, metadata, MATCH)
            reference = tone_phasor(iq, metadata, reference_channel, offset)
            if abs(reference) < min_reference:
                raise ValueError(f"Reference tone below minimum amplitude in {name}: {iq}")
            observed = tone_phasor(iq, metadata, reflected_channel, offset)
            ratios[name] = complex(observed / reference)

        frequency = baseline["centre_frequency_hz"] + offset
        if not math.isfinite(frequency) or frequency <= 0 or frequency in points:
            raise ValueError("Specify unique positive RF frequencies")
        result = {
            "frequency_hz": frequency, "tone_offset_hz": offset,
            "receiver_settings": {key: baseline.get(key) for key in MATCH},
            "measured_ratios": {name: serialize(value) for name, value in ratios.items()},
        }
        if transmission:
            through = ratios["through"]
            if abs(through) < 1e-6:
                raise ValueError("Through measurement is too close to zero")
            nominal = complex_pair(point.get("through_coefficient", [1, 0]))
            if nominal == 0:
                raise ValueError("Nominal through coefficient must be nonzero")
            coefficient = nominal * ratios["dut"] / through
            result.update(transmission_coefficient=serialize(coefficient),
                          standard_through_coefficient=serialize(nominal))
        else:
            supplied = point.get("standard_reflection_coefficients")
            if supplied is not None and set(supplied) != set(STANDARDS):
                raise ValueError("Supply open, short and load coefficients together")
            models = {name: complex_pair(supplied[name]) if supplied is not None else complex(value)
                      for name, value in STANDARDS.items()}
            coefficient = calibrate([ratios[name] for name in standards], ratios["dut"],
                                    list(models.values()))
            result.update(reflection_coefficient=serialize(coefficient),
                          standard_reflection_coefficients={
                              name: serialize(value) for name, value in models.items()
                          })
        magnitude = abs(coefficient)
        db = 20 * math.log10(magnitude) if magnitude else None
        result.update(magnitude=magnitude,
                      phase_degrees=math.degrees(math.atan2(coefficient.imag, coefficient.real))
                      if magnitude else None)
        if transmission:
            result["gain_db"] = db
        else:
            result["return_loss_db"] = -db if db is not None else None
        points[frequency] = result
    if not points:
        raise ValueError("Supply at least one frequency with standards and DUT")
    report = {
        "reference_channel": reference_channel, "minimum_reference_amplitude_fs": min_reference,
        "points": [points[f] for f in sorted(points)], "inputs": list(inputs.values()),
    }
    if transmission:
        report["transmitted_channel"] = reflected_channel
    else:
        report["reflected_channel"] = reflected_channel
        if all("standard_reflection_coefficients" not in point for point in spec["points"]):
            report["standard_reflection_coefficients"] = STANDARDS
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path, help="New result directory")
    parser.add_argument("--reference-channel", type=int, default=0)
    parser.add_argument("--measurement-channel", "--reflected-channel", type=int, default=1)
    parser.add_argument("--transmission", action="store_true",
                        help="measure DUT relative to a coherent through capture")
    parser.add_argument("--min-reference", type=float, required=True,
                        help="Minimum fitted reference amplitude in full-scale units")
    args = parser.parse_args()
    try:
        result = measure(args.spec, args.reference_channel, args.measurement_channel, args.min_reference,
                         transmission=args.transmission)
        args.output.mkdir()
        save_json(args.output / ("transmission.json" if args.transmission else "reflection.json"), result)
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
