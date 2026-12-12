from fractions import Fraction
from pathlib import Path
from random import Random
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SCALE = 1 << 17


def clamp(value, bits):
    return max(-(1 << (bits - 1)), min((1 << (bits - 1)) - 1, value))


def write_vectors(path):
    generator = Random(210)
    boundary = (0, 1, -1, SCALE // 2, -SCALE // 2, 3 * SCALE // 2, -3 * SCALE // 2,
                -(1 << 32), (1 << 32) - 1)
    previous_mode = 0
    pending = False
    held_sum, output = 0, 0
    with path.open("w") as vectors:
        for mode in (0, 1, 0):
            samples = [*boundary * 64, *(generator.randrange(-(1 << 32), 1 << 32)
                                        for _ in range(8192))]
            for index, sample in enumerate([0, *samples, 0]):
                reset = int(index % 2003 == 0 and (index > 0 or mode == previous_mode))
                valid = int(index > 0 and index % 13 != 0)
                rounded = clamp(round(Fraction(held_sum, SCALE)) if mode
                                else (held_sum + SCALE // 2) // SCALE, 16)
                if reset or previous_mode != mode:
                    held_sum, pending, out_valid = 0, False, False
                else:
                    out_valid = pending
                    if pending:
                        output = rounded
                    pending = bool(valid)
                    if valid:
                        held_sum = clamp(sample + held_sum - rounded * SCALE, 33)
                previous_mode = mode
                vectors.write(f"{reset} {mode} {valid} {sample & ((1 << 33) - 1):x} "
                              f"{int(out_valid)} {output & 0xFFFF:x}\n")


def test_rx_output_rounding_feedback_and_output_valid(tmp_path):
    write_vectors(tmp_path / "vectors.txt")
    lib = next((ROOT / "fpga").glob("*.srcs/**/dsp/round_sd.v")).parent
    executable = tmp_path / "sim"
    sources = (
        "round_sd", "round", "cic_dec_shifter", "sign_extend",
        "add2_and_clip_reg", "add2_and_clip", "clip",
    )
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_rx_output_round_tb", "-o", executable,
        *(lib / f"{name}.v" for name in sources),
        ROOT / "tests/rtl/b210_rx_output_round_tb.sv",
    ], check=True)
    result = subprocess.run(["vvp", executable], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "RX_OUTPUT_ROUND_PASS rows=26310" in result.stdout
