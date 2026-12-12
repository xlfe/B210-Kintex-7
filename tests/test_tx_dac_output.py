from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def test_tx_dac_output_rounding_idle_and_cycle_timing(tmp_path):
    fpga = ROOT / "fpga"
    executable = tmp_path / "sim"
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_tx_dac_output_tb", "-o", executable,
        next(fpga.rglob("radio_legacy.v")),
        next(fpga.rglob("cic_dec_shifter.v")),
        ROOT / "tests/rtl/b210_tx_dac_output_tb.sv",
    ], check=True)
    result = subprocess.run(["vvp", executable], text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "TX_DAC_OUTPUT_PASS" in result.stdout
