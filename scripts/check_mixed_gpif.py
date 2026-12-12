"""Verify mixed C2a, C2c and stock traffic at the vendor GPIF endpoint."""

import argparse
import os
from pathlib import Path
from struct import pack

from check_vendor_chains import DSP, ROOT, invoke
from check_vendor_fifos import vendor_sources
from narrowband_transport import NarrowbandHeader, pack_narrowband
from spectrum_transport import ReportHeader, pack_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="FPGA directory with generated vendor FIFO netlists")
    parser.add_argument("output", type=Path, help="new XSim output directory")
    args = parser.parse_args()
    vivado = os.environ.get("VIVADO_ROOT")
    if not vivado:
        parser.error("Set VIVADO_ROOT to the installed Vivado release")
    data = Path(vivado).resolve() / "data"
    options, vendor = vendor_sources(args.project)
    vendor.extend(DSP.parent / path for path in (
        "fifo/axi_fifo64_to_fifo32.v", "fifo/axi_packet_gate.v", "fifo/axi_fifo.v",
        "fifo/axi_fifo_flop.v", "gpif2/fifo64_to_gpif2.v",
    ))
    fifo = DSP.parent / "fifo"
    output = args.output.resolve()
    output.mkdir()
    invoke(output, "xvlog", [
        "-sv", *options,
        *(data / f"ip/xpm/xpm_{name}/hdl/xpm_{name}.sv" for name in ("cdc", "memory", "fifo")),
        *vendor,
        *(fifo / name for name in (
            "b210_rx_extension_mux.v", "b210_spectrum_report_fifo.v",
            "b210_spectrum_packetiser.v", "b210_spectrum_bus.v",
            "b210_narrowband_block_fifo.v", "b210_narrowband_packetiser.v", "b210_narrowband_bus.v",
        )),
        ROOT / "tests/rtl/b210_mixed_gpif_tb.sv",
    ])
    invoke(output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver",
        "b210_mixed_gpif_tb", "glbl", "-s", "mixed_gpif",
    ])
    console = invoke(output, "xsim", ["mixed_gpif", "-runall"])
    log = console.read_text()
    if "C2C_MIXED_GPIF_PASS" not in log:
        raise SystemExit(f"Mixed GPIF simulation failed. See {console}")

    actual = []
    packet = bytearray()
    for line in log.splitlines():
        if line.startswith("GPIF "):
            _, word, last = line.split()
            packet.extend(pack("<I", int(word, 16)))
            if last == "1":
                actual.append(bytes(packet))
                packet.clear()
    spectrum = list(pack_report(ReportHeader(0, 0, 473, 51, 9, 0, 0), 0,
                                list(range(1024, 2048)), list(range(2048, 3072))))
    narrowband = pack_narrowband(NarrowbandHeader(0, 0, 56, 67, 0, 3000, 0), 0,
                                 [(i, -i) for i in range(-64, 64)])
    stock = [pack("<IIII", 0x20000010 | (i << 16), 0xA0, 0xFEDCBA98, 0x76543210 + i)
             for i in range(2)]
    expected = [stock[0], spectrum[0], stock[1], narrowband, *spectrum[1:]]
    if packet or actual != expected:
        raise SystemExit(f"Unexpected bytes or arbitration order at the vendor GPIF endpoint. See {console}")
    print("Verified stock priority and all 11 mixed GPIF packets byte for byte")


if __name__ == "__main__":
    main()
