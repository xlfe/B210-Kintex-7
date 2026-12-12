"""Check the C2a report crossing and packetiser with the AMD XPM models."""

import argparse
import os
from pathlib import Path
from struct import pack, unpack_from

from check_vendor_chains import DSP, ROOT, invoke
from check_vendor_fifos import vendor_sources
from spectrum_transport import ReportHeader, pack_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for XSim output")
    parser.add_argument("--project", type=Path, help="build FPGA directory for the vendor GPIF variant")
    args = parser.parse_args()
    vivado = os.environ.get("VIVADO_ROOT")
    if not vivado:
        parser.error("Set VIVADO_ROOT to the installed Vivado release")
    data = Path(vivado).resolve() / "data"
    src = DSP.parent / "fifo"
    output = args.output.resolve()
    output.mkdir()
    if args.project:
        options, vendor = vendor_sources(args.project)
        options.extend(("-d", "C2A_VENDOR_GPIF"))
        vendor.extend(DSP.parent / path for path in (
            "fifo/axi_fifo64_to_fifo32.v", "fifo/axi_packet_gate.v",
            "fifo/axi_fifo.v", "fifo/axi_fifo_flop.v", "gpif2/fifo64_to_gpif2.v",
        ))
        glbl = []
    else:
        options, vendor = [], []
        glbl = [data / "verilog/src/glbl.v"]
    invoke(output, "xvlog", [
        "-sv", *options,
        *(data / f"ip/xpm/xpm_{name}/hdl/xpm_{name}.sv" for name in ("cdc", "memory", "fifo")),
        *glbl, *vendor,
        src / "b210_spectrum_report_fifo.v", src / "b210_spectrum_packetiser.v",
        src / "b210_rx_extension_mux.v", src / "b210_spectrum_bus.v",
        ROOT / "tests/rtl/b210_spectrum_report_fifo_tb.sv",
    ])
    invoke(output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver",
        "b210_spectrum_report_fifo_tb", "glbl", "-s", "spectrum_report_fifo",
    ])
    console = invoke(output, "xsim", ["spectrum_report_fifo", "-runall"])
    if "SPECTRUM_REPORT_FIFO_PASS packets=16 dropped=1" not in console.read_text():
        raise SystemExit(f"Report FIFO simulation did not pass. See {console}")

    observed = []
    stock = []
    order = []
    packet = bytearray()
    for line in (output / "output.txt").read_text().splitlines():
        word, last = line.split()
        value = int(word, 16)
        packet += pack("<II", value >> 32, value & 0xffffffff)
        if last == "1":
            sid, = unpack_from("<I", packet, 4)
            order.append(sid)
            (stock if sid == 0xa0 else observed).append(bytes(packet))
            packet.clear()
    expected = []
    for start, report in ((0, 0), (8, 2)):
        header = ReportHeader(1, report, 0x1234567800000000 + report,
                              0xc2a05000 + report, 9, 2, int(report != 0))
        expected.extend(pack_report(header, start,
                                    [0x100000000 + i + report for i in range(1024)],
                                    [0x2000000000 - i for i in range(1024)]))
    if packet or observed != expected:
        raise SystemExit("Report stream differs from the host's expected packets")
    expected_stock = [
        pack("<IIII", 0x20000010 | (i << 16), 0xa0, 0xfedcba98, 0x76543210 + i)
        for i in range(2)
    ]
    if stock != expected_stock or order[:3] != [0xa0, 0xc0, 0xa0]:
        raise SystemExit("Stock frames did not retain priority at packet boundaries")
    print("Verified 16 spectrum packets and two stock priority frames")


if __name__ == "__main__":
    main()
