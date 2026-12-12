from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def test_rx_cordic_reducer_in_existing_ddc_register(tmp_path):
    ddc = next((ROOT / "fpga").glob("*.srcs/**/dsp/ddc_chain.v"))
    image = tmp_path / "sim"
    subprocess.run([
        "iverilog", "-g2012", "-i", "-s", "b210_rx_cordic_tb", "-o", image,
        ddc, ROOT / "tests/rtl/b210_rx_cordic_tb.sv",
    ], check=True)
    result = subprocess.run(["vvp", image], check=True, capture_output=True, text=True)
    assert "RX_CORDIC_REDUCTION_PASS" in result.stdout
