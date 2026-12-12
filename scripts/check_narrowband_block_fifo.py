"""Check C2c block admission and packetisation using AMD's asynchronous FIFO model."""

import argparse
import os
from pathlib import Path
from shutil import copyfile
from struct import pack

from check_vendor_chains import DSP, ROOT, invoke
from narrowband_transport import NarrowbandHeader, pack_narrowband


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new XSim output directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lease", action="store_true", help="exercise rapid reopen across all eight queues")
    mode.add_argument("--radio", action="store_true", help="exercise the complete radio wrapper")
    mode.add_argument("--all", action="store_true", help="exercise eight receivers at full output rate")
    args = parser.parse_args()
    radio = args.radio or args.all
    vivado = os.environ.get("VIVADO_ROOT")
    if not vivado:
        parser.error("Set VIVADO_ROOT to the installed Vivado release")
    data = Path(vivado).resolve() / "data"
    fifo = DSP.parent / "fifo"
    output = args.output.resolve()
    output.mkdir()
    bench = "b210_narrowband_lease_tb" if args.lease else "b210_narrowband_block_fifo_tb"
    radio_sources = []
    if radio:
        bench = "b210_narrowband_radio_tb"
        radio_sources = [fifo / "b210_narrowband_radio.v", *sorted(DSP.glob("b210_narrowband_*.v"))]
        for name in ("narrowband_sine.mem", "narrowband_fir.mem"):
            copyfile(DSP / name, output / name)
    invoke(output, "xvlog", [
        "-sv", *(["-d", "C2C_ALL_RECEIVERS"] if args.all else []),
        *(data / f"ip/xpm/xpm_{name}/hdl/xpm_{name}.sv" for name in ("cdc", "memory", "fifo")),
        data / "verilog/src/glbl.v",
        fifo / "b210_narrowband_block_fifo.v", fifo / "b210_narrowband_packetiser.v",
        fifo / "b210_narrowband_bus.v", fifo / "b210_narrowband_lease.v", *radio_sources,
        ROOT / "tests/rtl" / f"{bench}.sv",
    ])
    invoke(output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver",
        bench, "glbl", "-s", "narrowband_fifo",
    ])
    console = invoke(output, "xsim", ["narrowband_fifo", "-runall"])
    log = console.read_text()
    marker = "C2NB_LEASE_PASS barriers=16" if args.lease else "C2NB_BLOCK_FIFO_PASS dropped=133"
    if radio:
        marker = "C2NB_RADIO_PASS"
    if marker not in log:
        raise SystemExit(f"Narrowband FIFO simulation failed. See {console}")
    packets = []
    packet = bytearray()
    for line in log.splitlines():
        if line.startswith("C2NB "):
            _, word, last = line.split()
            packet.extend(pack("<II", int(word[:8], 16), int(word[8:], 16)))
            if last == "1":
                packets.append(bytes(packet))
                packet.clear()
    expected = [
        pack_narrowband(NarrowbandHeader(4, 0, rate, epoch, seq, tick, dropped), wire,
                        [(i, -i) for i in range(first, first + 128)])
        for wire, (rate, epoch, seq, tick, dropped, first) in enumerate((
            (28, 1, 0, 10000, 0, 0), (112, 3, 2, 200000, 133, 2000),
        ))
    ]
    if args.lease:
        header = NarrowbandHeader(0, 0, 28, 2, 1, 20000, 0)
        expected = [pack_narrowband(header, 0, [(i, -i) for i in range(200, 328)])]
    if radio:
        sample = next(line.split()[1] for line in log.splitlines() if line.startswith("C2NB_RADIO_SAMPLE "))
        channels, blocks = (8, 3) if args.all else (1, 1)
        expected = [
            pack_narrowband(NarrowbandHeader(
                receiver, 0, 28, 0x31415926 + receiver, block,
                int(sample, 16) + 224 + block * 128 * 28, 0,
            ), block * channels + receiver, [(511, -384)] * 128)
            for block in range(blocks) for receiver in range(channels)
        ]
    if packet or packets != expected:
        raise SystemExit(f"Narrowband wire bytes disagree. See {console}")
    if radio:
        print(f"Verified radio settings, ADC codes and aperture timestamps for {len(expected)} C2c packets")
    elif args.lease:
        print("Verified two eight-queue lease barriers and one new-lease packet")
    else:
        print("Verified two complete C2c packets and 133 discarded sample codes")


if __name__ == "__main__":
    main()
