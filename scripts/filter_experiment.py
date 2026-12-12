"""Measure independent candidate filters for the NNJ offline experiments."""

import argparse
from importlib.metadata import version
import json
from pathlib import Path
import platform

import matplotlib
import numpy as np
from scipy.signal import freqz, remez

from dsp_reference import cic_fir_response
from offline_measure import fingerprint, save_json

matplotlib.use("Agg")
from matplotlib import pyplot as plt

SAMPLE_RATE_HZ = 56_000_000
PASS_EDGE = 0.42
STOP_EDGE = 0.49
FRACTION_BITS = 15
COEFFICIENT_BITS = 18


def compensation_taps(rate):
    """Fit an 11-tap symmetric FIR for a four-stage CIC, with unity DC gain."""
    frequency = np.linspace(0, PASS_EDGE, 1025)
    cic = cic_fir_response(frequency, rate)
    # For symmetric taps the zero-phase response is 1 + 2*sum(a_k*(cos(w*k)-1)).
    # Fit error after the CIC so the cascade is weighted uniformly.
    basis = 2 * (np.cos(2 * np.pi * frequency[:, None] * np.arange(1, 6)) - 1)
    side, *_ = np.linalg.lstsq(cic[:, None] * basis, 1 - cic, rcond=None)
    return np.r_[side[::-1], 1 - 2 * side.sum(), side]


def wideband_taps():
    """Design an independent 33-tap equiripple low-pass candidate."""
    return remez(33, [0, PASS_EDGE, STOP_EDGE, 0.5], [1, 0], fs=1)


def quantise_taps(taps):
    quantised = np.rint(taps * (1 << FRACTION_BITS)).astype(np.int64)
    limit = 1 << (COEFFICIENT_BITS - 1)
    if np.any(quantised < -limit) or np.any(quantised >= limit):
        raise ValueError("Coefficient overflow")
    return quantised


def db(response):
    return 20 * np.log10(np.maximum(np.abs(response), np.finfo(float).tiny))


def wideband_metrics(frequency, gain_db):
    return {
        "dc_gain_db": float(gain_db[0]),
        "passband_ripple_db": float(np.ptp(gain_db[frequency <= PASS_EDGE])),
        "stopband_rejection_db_relative_to_dc": float(
            gain_db[0] - np.max(gain_db[frequency >= STOP_EDGE])
        ),
    }


def load_coefficients(path):
    data = json.loads(path.read_text())
    bits, fraction = data["signed_coefficient_bits"], data["fraction_bits"]
    if type(bits) is not int or type(fraction) is not int or not 0 <= fraction < bits <= 53:
        raise ValueError("Expected 1–53 signed coefficient bits and fewer fractional bits")
    limit = 1 << (bits - 1)

    def checked_taps(taps, count):
        if len(taps) != count or any(type(tap) is not int or not -limit <= tap < limit for tap in taps):
            raise ValueError(f"Expected {count} signed integer taps within the declared width")
        return np.array(taps)

    rows = data["cic_compensation"]
    rates = [row["rate"] for row in rows]
    if any(type(rate) is not int for rate in rates) or sorted(rates) not in (
            list(range(2, 256)), list(range(1, 256))):
        raise ValueError("Expected unique CIC compensation rows for R2–R255")
    bank = {row["rate"]: checked_taps(row["signed_integer_taps"], 11)
            for row in rows if row["rate"] != 1}
    bank[1] = np.array([1 << fraction])
    return bits, fraction, bank, checked_taps(data["wideband_signed_integer_taps"], 33)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for coefficients and results")
    parser.add_argument("--coefficients", type=Path, help="JSON with supplied signed integer tap bank")
    args = parser.parse_args()
    if args.coefficients:
        bits, fraction, bank, fixed = load_coefficients(args.coefficients)
        taps = None
    else:
        bits, fraction = COEFFICIENT_BITS, FRACTION_BITS
        bank = {rate: quantise_taps(compensation_taps(rate)) for rate in range(2, 256)}
        bank[1] = np.array([1 << fraction])
        taps = wideband_taps()
        fixed = quantise_taps(taps)
    scale = 1 << fraction
    args.output.mkdir()

    pass_grid = np.linspace(0, PASS_EDGE, 1025)
    cascade_rows = []
    coefficient_rows = []
    figure, axis = plt.subplots()
    for rate in range(1, 256):
        cic = db(cic_fir_response(pass_grid, rate))
        rate_taps = bank[rate]
        compensated = db(cic_fir_response(pass_grid, rate, taps=rate_taps / scale))
        gain = float(compensated[-1] - cic[-1])
        cascade_rows.append((rate, cic[-1], compensated[-1], gain, np.ptp(compensated)))
        coefficient_rows.append({"rate": rate, "signed_integer_taps": rate_taps.tolist()})
        if rate in (2, 7, 128, 255):
            axis.plot(pass_grid, compensated, label=f"R{rate} cascade")
        if rate == 7:
            axis.plot(pass_grid, cic, "--", label="R7 uncompensated")
    axis.set(xlabel="Frequency / output sample rate", ylabel="Gain (dB)")
    axis.legend()
    figure.savefig(args.output / "cic-compensation.png")
    plt.close(figure)
    np.savetxt(
        args.output / "cic-compensation.csv", cascade_rows, delimiter=",", comments="",
        header="rate,cic_edge_db,cascade_edge_db,edge_recovery_db,passband_ripple_db",
        fmt=["%d", "%.9f", "%.9f", "%.9f", "%.9f"],
    )

    frequency = np.unique(np.r_[np.linspace(0, 0.5, 32769), PASS_EDGE, STOP_EDGE])
    _, fixed_response = freqz(fixed / scale, worN=2 * np.pi * frequency)
    fixed_db = db(fixed_response)
    curves = {}
    if taps is not None:
        _, floating_response = freqz(taps, worN=2 * np.pi * frequency)
        curves["float_gain_db"] = db(floating_response)
    curves["quantised_gain_db"] = fixed_db
    offset_hz = frequency * SAMPLE_RATE_HZ
    np.savetxt(
        args.output / "wideband.csv", np.column_stack([offset_hz, *curves.values()]),
        delimiter=",", header=",".join(["positive_offset_hz", *curves]), comments="",
    )
    figure, axis = plt.subplots()
    if "float_gain_db" in curves:
        axis.plot(offset_hz / 1e6, np.maximum(curves["float_gain_db"], -100), label="Floating point")
    axis.plot(offset_hz / 1e6, np.maximum(fixed_db, -100), "--", label="Quantised")
    for edge in (PASS_EDGE, STOP_EDGE):
        axis.axvline(edge * SAMPLE_RATE_HZ / 1e6, linestyle=":", color="grey")
    axis.set(xlabel="Positive frequency offset (MHz)", ylabel="Gain (dB)")
    axis.legend()
    figure.savefig(args.output / "wideband.png")
    plt.close(figure)

    save_json(args.output / "coefficients.json", {
        "signed_coefficient_bits": bits, "fraction_bits": fraction,
        "cic_compensation": coefficient_rows,
        "wideband_float": taps.tolist() if taps is not None else None,
        "wideband_signed_integer_taps": fixed.tolist(),
    })
    save_json(args.output / "measurements.json", {
        "evidence": ("Modelled supplied fixed-point filters" if args.coefficients
                     else "Modelled independent candidate filters"),
        "cic_compensation": {
            "r1_bypassed": True, "first_rate": 2, "last_rate": 255,
            "r7_edge_recovery_db": cascade_rows[6][3],
            "worst_cascade_passband_ripple_db": max(row[4] for row in cascade_rows[1:]),
            "passband_edge_output_fs": PASS_EDGE,
        },
        "wideband": {
            "sample_rate_hz": SAMPLE_RATE_HZ,
            "passband_edge_hz": PASS_EDGE * SAMPLE_RATE_HZ,
            "stopband_edge_hz": STOP_EDGE * SAMPLE_RATE_HZ,
            "floating": (wideband_metrics(frequency, curves["float_gain_db"])
                         if "float_gain_db" in curves else None),
            "quantised": wideband_metrics(frequency, fixed_db),
        },
    })
    save_json(args.output / "manifest.json", {
        "coefficient_input": fingerprint(args.coefficients) if args.coefficients else None,
        "tools": {
            "python": platform.python_version(),
            **{name: version(name) for name in ("numpy", "scipy", "matplotlib")},
        },
        "analysis_scripts": [
            fingerprint(Path(__file__)),
            fingerprint(Path(__file__).with_name("dsp_reference.py")),
        ],
        "design": {
            "cic": ("Supplied taps" if args.coefficients
                    else "11-tap unity-DC least squares through 0.42 output Fs"),
            "wideband": "Supplied taps" if args.coefficients else "33-tap equal-weight Remez low pass",
            "measurement_grid_points": len(frequency),
            "plot_floor_db": -100,
        },
    })


if __name__ == "__main__":
    main()
