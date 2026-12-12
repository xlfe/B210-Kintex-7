"""Measure the complex wideband FIR response in the assembled DDC."""

import argparse
import json
import math
import os
from pathlib import Path

import numpy as np

from check_vendor_chains import ROOT, invoke, save_json

FREQUENCIES = (0, -49, -42, -25, 25, 42, 49)


def read_response(console, expected_mode):
    responses = {}
    complete = False
    for line in console.read_text(errors="replace").splitlines():
        if line == "D4_EDGE_PASS":
            complete = True
        if line.startswith("D4_EDGE "):
            _, mode, frequency, real, imag = line.split()
            key = int(frequency)
            value = complex(float(real), float(imag))
            if int(mode) != expected_mode or key in responses or not np.isfinite(value) or value == 0:
                raise ValueError(f"Invalid tone measurement in {console}")
            responses[key] = value
    if not complete or responses.keys() != set(FREQUENCIES):
        raise ValueError(f"Incomplete tone measurement in {console}")
    return responses


def compare(bypass, enabled):
    bank = json.loads((ROOT / "tests/fixtures/d4/wideband-bank.json").read_text())
    taps = np.asarray(bank["signed_integer_taps"]) / 32768
    cases = []
    for key in FREQUENCIES:
        frequency = key / 100
        observed = enabled[key] / bypass[key]
        # The 33 taps account for the group delay. Seven further clocks
        # come from registering the wideband path relative to bypass.
        expected = np.exp(-2j * np.pi * frequency * (np.arange(taps.size) + 7)) @ taps
        error = abs(observed - expected)
        if error > 0.0005:
            raise ValueError(f"Complex response differs by {error:.5g} at {frequency} Fs")
        cases.append({
            "frequency_over_fs": frequency,
            "frequency_at_56_msps_hz": round(frequency * 56_000_000),
            "gain_db": 20 * math.log10(abs(observed)),
            "model_gain_db": 20 * math.log10(abs(expected)),
            "complex_error": float(error),
        })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path)
    parser.add_argument("output", type=Path, help="new simulation output directory")
    args = parser.parse_args()
    if not os.environ.get("VIVADO_ROOT"):
        parser.error("Set VIVADO_ROOT to the matching Vivado release")
    args.output.mkdir()
    invoke(args.output, "xvlog", ["-sv", args.netlist.resolve(), ROOT / "tests/rtl/wideband_sweep_tb.sv"])
    invoke(args.output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver", "wideband_sweep_tb", "glbl", "-s", "wideband",
    ])
    responses = []
    for mode in (0, 1):
        options = ["-testplusarg", "wideband_rx"] if mode else []
        console = invoke(args.output, "xsim", ["wideband", *options, "-runall"])
        console = console.rename(args.output / f"xsim-wideband-{mode}.txt")
        responses.append(read_response(console, mode))
    save_json(args.output / "wideband-response.json", {"cases": compare(*responses)})


if __name__ == "__main__":
    main()
