from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def test_rx_prescale_rounding_and_clip_strobe(tmp_path):
    lib = next((ROOT / "fpga").glob("*.srcs/**/dsp/ddc_chain.v")).parent
    output = tmp_path / "sim"
    subprocess.run([
        "iverilog", "-g2012", "-i", "-s", "b210_rx_prescale_tb", "-o", output,
        *(lib / name for name in ("ddc_chain.v", "cic_dec_shifter.v", "round.v", "clip.v", "clip_reg.v")),
        ROOT / "tests/rtl/b210_rx_prescale_tb.sv",
    ], check=True)
    result = subprocess.run(["vvp", output], check=True, capture_output=True, text=True)
    assert "RX_PRESCALE_REDUCTION_PASS" in result.stdout
