"""Check vendor FIFOs or a standalone XPM reference FIFO with XSim."""

import argparse
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def vendor_sources(project):
    sources = next(project.resolve().glob("*.srcs/sources_1"))
    lib = sources / "imports/B210_Project_Firmwire/lib"
    rtl = [lib / path for path in (
        "fifo/axi_fifo_2clk.v", "fifo/axi_fifo_flop2.v", "fifo/axi_fifo_bram.v",
        "control/synchronizer.v", "control/synchronizer_impl.v", "control/ram_2port.v",
    )]
    netlists = [
        sources / f"ip/{name}/{name}_sim_netlist.v"
        for name in ("fifo_short_2clk", "fifo_4k_2clk")
    ]
    return ["-i", lib / "control"], [*rtl, *netlists]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, nargs="?", help="saved Vivado build's fpga directory")
    parser.add_argument("output", type=Path, help="new directory for XSim output")
    parser.add_argument("--xpm", action="store_true", help="use a standalone XPM FIFO")
    args = parser.parse_args()
    if args.xpm == (args.project is not None):
        parser.error("Supply either a saved Vivado project or --xpm")
    vivado = os.environ.get("VIVADO_ROOT")
    if not vivado:
        parser.error("Set VIVADO_ROOT to the matching Vivado installation")
    if args.xpm:
        data = Path(vivado).resolve() / "data"
        options = ["-d", "REFERENCE_XPM"]
        sources = [data / f"ip/xpm/xpm_{name}/hdl/xpm_{name}.sv" for name in ("cdc", "memory", "fifo")]
        sources.extend([data / "verilog/src/glbl.v", ROOT / "tests/rtl/reference_xpm_fifo.sv"])
    else:
        options, sources = vendor_sources(args.project)
    sources.append(ROOT / "tests/rtl/vendor_fifo_tb.sv")
    for path in sources:
        if not path.is_file():
            parser.error(f"Missing simulation input: {path}")
    output = args.output.resolve()
    output.mkdir()
    for tool, options in (
        ("xvlog", ["-sv", *options, *sources]),
        ("xelab", ["--timescale", "1ns/1ps", "-L", "unisims_ver", "vendor_fifo_tb", "glbl", "-s", "vendor_fifo"]),
        ("xsim", ["vendor_fifo", "-runall"]),
    ):
        logfile = output / f"{tool}-console.txt"
        with logfile.open("w") as log:
            outcome = subprocess.run(
                [ROOT / "scripts/vivado-sandbox", "--tool", tool, *options],
                cwd=output, stdout=log, stderr=subprocess.STDOUT,
            )
        if outcome.returncode:
            raise SystemExit(f"{tool} failed. See {logfile}")
    console = logfile.read_text(errors="replace")
    expected = (
        f"FIFO_SIZE_{size}_PASS write_half_ns={write} read_half_ns={read} words=6000"
        for size in (0, 11)
        for write, read in ((5, 7), (7, 5))
    )
    if not all(token in console for token in expected):
        raise SystemExit(f"FIFO scoreboard did not finish successfully. See {logfile}")
    print("\n".join(line for line in console.splitlines() if line.startswith("FIFO_SIZE_")))


if __name__ == "__main__":
    main()
