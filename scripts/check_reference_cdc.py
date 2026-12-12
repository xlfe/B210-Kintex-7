"""Verify snapshots across the C1a vendor FIFO with two clocks."""

import argparse
from pathlib import Path

from check_vendor_chains import DSP, ROOT, invoke
from check_vendor_fifos import vendor_sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="Vivado build's fpga directory")
    parser.add_argument("output", type=Path, help="new XSim output directory")
    args = parser.parse_args()
    options, sources = vendor_sources(args.project)
    output = args.output.resolve()
    output.mkdir()
    sources.extend(DSP.parent / file for file in (
        "timing/b210_reference_pps.v", "timing/b210_pps.v",
    ))
    invoke(output, "xvlog", [
        "-sv", *options, *sources, ROOT / "tests/rtl/b210_reference_readback_tb.sv",
    ])
    invoke(output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver", "b210_reference_readback_tb",
        "glbl", "-s", "reference_cdc",
    ])
    for swapped, options in enumerate(([], ["-testplusarg", "swap_clocks"])):
        log = invoke(output, "xsim", ["reference_cdc", *options, "-runall"])
        case_log = output / f"xsim-clock-ratio-{swapped}.txt"
        log.rename(case_log)
        marker = f"C1A_REFERENCE_READBACK_PASS swapped={swapped}"
        if marker not in case_log.read_text(errors="replace"):
            raise SystemExit(f"Reference snapshot crossing failed. See {case_log}")
        print(marker)


if __name__ == "__main__":
    main()
