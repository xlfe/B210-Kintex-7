"""Compare F2b patterns through the vendor's functional DDC netlist."""

import argparse
from pathlib import Path

from check_vendor_chains import DSP, ROOT, invoke


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist", type=Path, help="netlist from check_vendor_chains.py")
    parser.add_argument("output", type=Path, help="new XSim output directory")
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
    console = invoke(output, "xsim", ["pattern_chains", "-runall"])
    result = console.read_text(errors="replace")
    if "RX_PATTERN_DDC_PASS" not in result:
        raise SystemExit(f"Pattern DDC simulation did not pass. See {console}")
    print("\n".join(line for line in result.splitlines() if line.startswith("RX_PATTERN_DDC")))


if __name__ == "__main__":
    main()
