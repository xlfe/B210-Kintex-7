"""Verify the D3 compensation boundary with the vendor RX packet RTL in XSim."""

import argparse
import os
from pathlib import Path
import shutil

from check_vendor_chains import DSP, ROOT, invoke


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for simulation output")
    parser.add_argument("--wideband", action="store_true", help="exercise the full-rate FIR")
    args = parser.parse_args()
    if not os.environ.get("VIVADO_ROOT"):
        parser.error("Set VIVADO_ROOT to the installed Vivado release")

    output = args.output.resolve()
    output.mkdir()
    shutil.copyfile(DSP / "cic_compensation.mem", output / "cic_compensation.mem")
    lib = DSP.parent
    invoke(output, "xvlog", [
        "--relax",
        Path(os.environ["VIVADO_ROOT"]) / "data/verilog/src/glbl.v",
        *sorted(DSP.glob("b210_cic_compensation*.v")), DSP / "b210_wideband_fir.v",
        *(lib / name for name in (
            "fifo/axi_fifo.v", "fifo/axi_fifo_short.v", "control/setting_reg.v",
            "timing/time_compare.v", "vita_200/new_rx_framer.v", "vita_200/new_rx_control.v",
        )),
    ])
    invoke(output, "xvlog", ["-sv", ROOT / "tests/rtl/compensation_packet_tb.sv"])
    invoke(output, "xelab", [
        "--relax", "--timescale", "1ns/1ps", "-L", "unisims_ver",
        *(['-generic_top', 'WIDEBAND=1'] if args.wideband else []),
        "compensation_packet_tb", "glbl", "-s", "packets",
    ])
    console = invoke(output, "xsim", ["packets", "-runall"])
    for line in console.read_text(errors="replace").splitlines():
        if line.startswith(f"RX_FILTER_PACKET_PASS wideband={int(args.wideband)} "):
            print(line)
            return
    raise SystemExit(f"Packet simulation did not complete. See {console}")


if __name__ == "__main__":
    main()
