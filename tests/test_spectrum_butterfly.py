from fractions import Fraction
from pathlib import Path
from random import Random
import subprocess

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 1 << 18
SCALE = 1 << 16


def expected(codes):
    ai, aq, bi, bq, wi, wq = codes
    result = []
    for left, product in ((ai, bi * wi - bq * wq), (aq, bi * wq + bq * wi)):
        result.append(round((left + Fraction(product, SCALE)) / 2))
        result.append(round((left - Fraction(product, SCALE)) / 2))
    packed = int(any(not -LIMIT <= value < LIMIT for value in result))
    for value in (result[0], result[2], result[1], result[3]):
        packed = (packed << 19) | (max(-LIMIT, min(LIMIT - 1, value)) & 0x7ffff)
    return packed


def test_spectrum_butterfly_codes_and_latency(tmp_path):
    random = Random(210)
    cases = [
        (0, 0, 1, -1, SCALE, 0),
        (2, -2, 1, -1, SCALE, 0),
        (LIMIT - 1, 0, LIMIT - 1, LIMIT - 1, 46341, -46341),
        (-LIMIT, 0, -LIMIT, -LIMIT, 46341, -46341),
    ]
    cases.extend(
        tuple(random.randrange(-LIMIT, LIMIT) for _ in range(4))
        + (random.randrange(-SCALE, SCALE + 1), random.randrange(-SCALE, SCALE + 1))
        for _ in range(4096)
    )
    with (tmp_path / "vectors.txt").open("w") as output:
        output.write("1 0 0 0 0 0 0 0 0\n")
        for i, codes in enumerate(cases):
            if i % 17 == 11:
                output.write("0 0 0 0 0 0 0 0 0\n")
            packed_inputs = [f"{code & mask:x}" for code, mask in zip(
                codes, [0x7ffff] * 4 + [0x3ffff] * 2, strict=True,
            )]
            output.write(f"0 1 {' '.join(packed_inputs)} {expected(codes):x}\n")
        output.write("0 0 0 0 0 0 0 0 0\n" * 2)
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_spectrum_butterfly_tb", "-o", "sim",
        next((ROOT / "fpga").rglob("b210_spectrum_butterfly.v")),
        ROOT / "tests/rtl/b210_spectrum_butterfly_tb.sv",
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "sim"], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SPECTRUM_BUTTERFLY_PASS 4100 outputs" in result.stdout
