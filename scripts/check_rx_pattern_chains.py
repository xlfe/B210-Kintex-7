"""Compare F2b patterns through the vendor's functional DDC netlist."""

import argparse
from pathlib import Path

from check_vendor_chains import DSP, ROOT, invoke


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path, help="netlist from check_vendor_chains.py")
    parser.add_argument("output", type=Path, help="new XSim output directory")
    parser.add_argument("--rx-cic-modes", action="store_true", help="include R1 and R7 rounding trials")
    parser.add_argument("--rx-cordic", action="store_true", help="include R1 and R7 CORDIC rounding trials")
    parser.add_argument("--rx-prescale", action="store_true", help="include R1 and R7 pre-scaler rounding trials")
    parser.add_argument("--rx-output", action="store_true", help="include R1 and R7 RX output rounding trials")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir()
    invoke(output, "xvlog", [
        "-sv", args.netlist.resolve(), DSP.parent / "control/user_settings.v",
        ROOT / "tests/rtl/b210_rx_pattern_chains_tb.sv",
    ])
    invoke(output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver", "b210_rx_pattern_chains_tb",
        "glbl", "-s", "pattern_chains",
    ])
    cases = ((),)
    if args.rx_cic_modes:
        cases += (("rx_cic_rne",), ("rx_cic_rate_7",),
                  ("rx_cic_rate_7", "rx_cic_rne"))
    if args.rx_cordic:
        cases += (("rx_cordic_rne",), ("rx_cic_rate_7", "rx_cordic_rne"))
    if args.rx_prescale:
        cases += (("rx_prescale_rne",), ("rx_cic_rate_7", "rx_prescale_rne"))
    if args.rx_output:
        cases += (("rx_output_rne",), ("rx_cic_rate_7", "rx_output_rne"))
    for index, plusargs in enumerate(cases):
        options = [arg for value in plusargs for arg in ("-testplusarg", value)]
        console = invoke(output, "xsim", ["pattern_chains", *options, "-runall"])
        case_log = output / f"xsim-case-{index}.txt"
        console.rename(case_log)
        result = case_log.read_text(errors="replace")
        if "RX_PATTERN_DDC_PASS" not in result:
            raise SystemExit(f"Pattern DDC simulation did not pass. See {case_log}")
        print("\n".join(line for line in result.splitlines() if line.startswith("RX_PATTERN_DDC")))


if __name__ == "__main__":
    main()
