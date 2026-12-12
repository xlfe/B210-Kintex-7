"""Measure the R7 passband in the assembled Vivado DDC functional netlist."""

import argparse
import math
import os
import json
from pathlib import Path

import numpy as np

from check_vendor_chains import ROOT, invoke, save_json
from design_compensation import measured_response
from dsp_reference import cic_fir_response

FREQUENCIES = (0, 21, 35, 42)


def read_power(console, expected_mode):
    powers = {}
    complete = False
    for line in console.read_text(errors="replace").splitlines():
        if line == "D3_EDGE_PASS":
            complete = True
        if line.startswith("D3_EDGE "):
            _, mode, halfbands, centi_fs, power = line.split()
            key = (int(halfbands), int(centi_fs))
            power = float(power)
            if int(mode) != expected_mode or key in powers or not math.isfinite(power) or power <= 0:
                raise ValueError(f"Invalid sweep measurement in {console}")
            powers[key] = power
    if not complete or powers.keys() != {(hb, fs) for hb in range(3) for fs in FREQUENCIES}:
        raise ValueError(f"Incomplete sweep in {console}")
    return powers


def compare(vendor, enabled):

    fixture = ROOT / "tests/fixtures/d3"
    halfband = json.loads((fixture / "measured-halfbands.json").read_text())
    rows = json.loads((fixture / "combined-bank.json").read_text())["rows"]
    taps = [halfband[name]["signed_integer_taps"] for name in ("hbdec1", "hbdec2")]
    frequency = np.asarray(FREQUENCIES) / 100
    cases = []
    for hb in range(3):
        coeff = next(row["signed_integer_taps"] for row in rows if row["rate"] == 7 and row["halfbands"] == hb)
        cascade = cic_fir_response(frequency / (1 << hb), 7) * measured_response(frequency, taps[:hb])
        correction = np.cos(2 * np.pi * frequency[:, None] * np.arange(-5, 6)) @ coeff / 32768
        for i, fs in enumerate(FREQUENCIES):
            observed = [10 * math.log10(p[hb, fs] / p[hb, 0]) for p in (vendor, enabled)]
            model = [20 * math.log10(gain) for gain in (cascade[i], cascade[i] * correction[i])]
            if max(abs(a - b) for a, b in zip(observed, model, strict=True)) > 0.15:
                raise ValueError(f"Measured response {observed} disagrees with model {model} at HB{hb}, Fs={fs/100}")
            cases.append({"halfbands": hb, "frequency_over_output_fs": fs / 100,
                          "bypass_db": observed[0], "compensated_db": observed[1],
                          "model_bypass_db": model[0], "model_compensated_db": model[1]})
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path)
    parser.add_argument("output", type=Path, help="new simulation output directory")
    args = parser.parse_args()
    if not os.environ.get("VIVADO_ROOT"):
        parser.error("Set VIVADO_ROOT to the matching Vivado release")
    args.output.mkdir()
    invoke(args.output, "xvlog", ["-sv", args.netlist.resolve(), ROOT / "tests/rtl/compensation_sweep_tb.sv"])
    invoke(args.output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver",
        "compensation_sweep_tb", "glbl", "-s", "edge",
    ])
    powers = []
    for mode in (0, 1):
        options = ["-testplusarg", "compensation"] if mode else []
        console = invoke(args.output, "xsim", ["edge", *options, "-runall"])
        console = console.rename(args.output / f"xsim-mode-{mode}.txt")
        powers.append(read_power(console, mode))
    cases = compare(*powers)
    save_json(args.output / "edge-response.json", {"rate": 7, "cases": cases})


if __name__ == "__main__":
    main()
