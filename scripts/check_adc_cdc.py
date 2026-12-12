"""Exercise ADC snapshot commands through the vendor asynchronous FIFO pair."""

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
        "control/b210_adc_monitor.v", "control/user_settings.v", "control/setting_reg.v",
        "control_200/radio_ctrl_proc.v", "timing/time_compare.v",
    )]
    invoke(output, "xvlog", ["-sv", *options, *sources, ROOT / "tests/rtl/b210_adc_cdc_tb.sv"])
    invoke(output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver", "b210_adc_cdc_tb", "glbl", "-s", "adc_cdc",
    ])
    log = invoke(output, "xsim", ["adc_cdc", "-runall"])
    result = log.read_text(errors="replace")
    if any(f"ADC_CDC_PASS case={index}" not in result for index in (0, 1)):
        raise SystemExit(f"ADC control CDC bench failed. See {log}")
    print("\n".join(line for line in result.splitlines() if line.startswith("ADC_CDC_PASS")))


if __name__ == "__main__":
    main()
