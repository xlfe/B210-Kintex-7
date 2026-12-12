"""Compare vendor CIC width reduction with a candidate signed RNE reducer."""

import argparse
import csv
from fractions import Fraction
from pathlib import Path

from dsp_reference import round_nearest_even_saturate, signed_wrap


def compare(shift, bits, max_shift):
    scale = 1 << shift
    limit = 1 << (bits - 1)
    # Cover every residue for small shifts and sample the same grid at wider shifts.
    residues = range(0, scale, max(1, scale // 256))
    values = [
        sign * (level * scale + residue)
        for level in (2, 3)
        for residue in residues
        for sign in (-1, 1)
    ]
    vendor = [signed_wrap(value >> shift, bits) for value in values]
    candidate = [round_nearest_even_saturate(value, shift, bits) for value in values]
    # The exact unquantised mean is zero because each input has its negation.
    at_limits = (-limit * scale - scale, limit * scale)
    # At the widest shift these probes lie outside the RTL input width.
    reachable = shift < max_shift
    return {
        "vectors": len(values),
        "output_bits": bits,
        "vendor_mean_error_lsb": str(Fraction(sum(vendor), len(values))),
        "candidate_mean_error_lsb": str(Fraction(sum(candidate), len(values))),
        "vendor_below_min": signed_wrap(at_limits[0] >> shift, bits) if reachable else None,
        "candidate_below_min": round_nearest_even_saturate(at_limits[0], shift, bits) if reachable else None,
        "vendor_above_max": signed_wrap(at_limits[1] >> shift, bits) if reachable else None,
        "candidate_above_max": round_nearest_even_saturate(at_limits[1], shift, bits) if reachable else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new CSV file")
    args = parser.parse_args()
    rows = []
    for direction, exponent, bits in (("rx", 4, 24), ("tx", 3, 18)):
        for rate in range(1, 129):
            shift = (rate**exponent - 1).bit_length()
            rows.append({
                "direction": direction, "rate": rate, "shift": shift,
                **compare(shift, bits, 7 * exponent),
            })
    with args.output.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
