"""Run the combined C0 RTL bench through the vendor GPIF receive FIFO."""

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
    lib = DSP.parent
    sources += [lib / name for name in (
        "fifo/b210_extension_probe.v", "fifo/b210_rx_extension_mux.v",
        "fifo/axi_fifo64_to_fifo32.v", "fifo/axi_packet_gate.v",
        "fifo/axi_fifo.v", "fifo/axi_fifo_flop.v",
        "gpif2/fifo64_to_gpif2.v",
    )]
    invoke(output, "xvlog", [
        "-sv", "-d", "C0_VENDOR_CDC", *options, *sources,
        ROOT / "tests/rtl/b210_c0_transport_tb.sv",
    ])
    invoke(output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver",
        "b210_c0_transport_tb", "glbl", "-s", "c0_gpif",
    ])
    log = invoke(output, "xsim", ["c0_gpif", "-runall"])
    if "C0 combined RX transport passed" not in log.read_text(errors="replace"):
        raise SystemExit(f"C0 GPIF bench failed. See {log}")
    print("C0 combined RX transport passed through the vendor GPIF FIFO")


if __name__ == "__main__":
    main()
