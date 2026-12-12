"""Generate an exact-unity Q15 bank for the D3 compensation FIR."""

import argparse
import json
from pathlib import Path

from scipy.signal import freqz

import numpy as np

from dsp_reference import cic_fir_response
from filter_experiment import COEFFICIENT_BITS, FRACTION_BITS, PASS_EDGE, db, quantise_taps
from offline_measure import fingerprint


def measured_response(frequency, halfbands):
    response = np.ones_like(frequency)
    for index, taps in enumerate(halfbands):
        normalised = np.asarray(taps, dtype=float) / sum(taps)
        _, gain = freqz(normalised, worN=2 * np.pi * frequency / (1 << (len(halfbands) - index)))
        response *= np.abs(gain)
    return response


def design_row(rate, halfbands, frequency, halfband_taps):
    # The new FIR runs at the final rate. The CIC response upstream is
    # expressed in units of its higher, pre-halfband output rate.
    cic = cic_fir_response(frequency / (1 << halfbands), rate)
    basis = 2 * (np.cos(2 * np.pi * frequency[:, None] * np.arange(1, 6)) - 1)
    baseline = cic * measured_response(frequency, halfband_taps[:halfbands])
    side, *_ = np.linalg.lstsq(baseline[:, None] * basis, 1 - baseline, rcond=None)
    taps = quantise_taps(np.r_[side[::-1], 1 - 2 * side.sum(), side])
    scale = 1 << FRACTION_BITS
    centre = len(taps) // 2
    taps[centre] += scale - int(taps.sum())
    limit = 1 << (COEFFICIENT_BITS - 1)
    if not -limit <= taps[centre] < limit:
        raise ValueError(f"Unity correction is outside the coefficient width at R{rate}")
    response = np.cos(2 * np.pi * frequency[:, None] * np.arange(-5, 6)) @ taps / scale
    cascade = db(baseline * response)
    abs_sum = int(np.abs(taps).sum())
    input_limit = (1 << 23) - 1
    safe_input = input_limit * scale // abs_sum
    accumulator_bound = (1 << 23) * abs_sum
    return {
        "rate": rate,
        "halfbands": halfbands,
        "signed_integer_taps": taps.tolist(),
        "dc_gain_code": int(taps.sum()),
        "l1_gain": abs_sum / scale,
        "worst_case_no_clip_input_code": safe_input,
        "accumulator_signed_bits": accumulator_bound.bit_length() + 1,
        "cascade_passband_ripple_db": float(np.ptp(cascade)),
        "cascade_edge_db": float(cascade[-1]),
        "uncompensated_edge_db": float(db(baseline)[-1]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON coefficient manifest")
    parser.add_argument("--halfband-impulse", type=Path, help="measured default vendor halfband taps")
    args = parser.parse_args()
    measured_source = None
    if args.halfband_impulse:
        measured_source = fingerprint(args.halfband_impulse)
        measured_source["path"] = args.halfband_impulse.name
        measured = json.loads(args.halfband_impulse.read_text())
        halfband_taps = [measured[name]["signed_integer_taps"] for name in ("hbdec1", "hbdec2")]
        if any(not taps or taps != taps[::-1] or not sum(taps) for taps in halfband_taps):
            parser.error("expected symmetric nonzero-DC vendor halfband taps")
    else:
        halfband_taps = []
    grid = np.linspace(0, PASS_EDGE, 1025)
    bank = [design_row(rate, halfbands, grid, halfband_taps)
            for rate in range(2, 256) for halfbands in range(3)]
    with args.output.open("x") as output:
        json.dump({
            "response_scope": ("CIC and measured vendor halfband responses, relative to upstream DC"
                               if halfband_taps else "CIC only, vendor halfband responses excluded"),
            "measured_halfbands": measured_source,
            "hardware_rates": [2, 128],
            "model_only_rates": [129, 255],
            "bypass_rate": 1,
            "fraction_bits": FRACTION_BITS,
            "coefficient_bits": COEFFICIENT_BITS,
            "rows": bank,
        }, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
