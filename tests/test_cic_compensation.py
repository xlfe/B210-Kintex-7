from fractions import Fraction
import json
from pathlib import Path
from random import Random
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from pack_compensation_rom import pack_bank

FIXTURES = ROOT / "tests/fixtures/d3"
LIB = next((ROOT / "fpga").glob("*.srcs/**/dsp/b210_cic_compensation.v")).parent
LIMIT = 1 << 23


def write_vectors(path, rows):
    random = Random(210)
    with path.open("w") as output:
        for row in rows:
            if row["rate"] > 128:
                continue
            taps = row["signed_integer_taps"]
            packed = sum((tap & 0x3FFFF) << (18 * i) for i, tap in enumerate(taps[:6]))
            rails = [LIMIT - 1 if tap >= 0 else -LIMIT for tap in taps]
            samples = [32768, *([0] * 10), *rails, *[-v-1 for v in rails],
                       *[random.randrange(-LIMIT, LIMIT) for _ in range(32)]]
            output.write(f"1 0 {packed:027x} 000000 000000\n")
            history = [0] * len(taps)
            for index, sample in enumerate(samples):
                if index % 8 == 2:
                    output.write(f"0 0 {packed:027x} a1b2c3 000000\n")
                history = [sample, *history[:-1]]
                acc = sum(code * tap for code, tap in zip(history, taps, strict=True))
                rounded = max(-LIMIT, min(LIMIT - 1, round(Fraction(acc, 32768))))
                output.write(f"0 1 {packed:027x} {sample & 0xFFFFFF:06x} {rounded & 0xFFFFFF:06x}\n")
            output.write(f"0 0 {packed:027x} 000000 000000\n" * 4)


@pytest.fixture(scope="module")
def rows():
    return json.loads((FIXTURES / "combined-bank.json").read_text())["rows"]


def test_rom_matches_manifest(rows):
    assert len(rows) == 762
    assert (LIB / "cic_compensation.mem").read_text() == "".join(
        f"{word:027x}\n" for word in pack_bank(rows)
    )


@pytest.mark.parametrize(("case", "marker"), [
    ("bank", "D3_COEFFICIENT_BANK_PASS"),
    ("fir", "D3_FIR_RTL_PASS"),
    ("stream", "D3_COMPENSATION_STREAM_PASS"),
    ("ddc", "D3_COMPENSATION_DDC_PASS"),
])
def test_compensation_rtl(tmp_path, rows, case, marker):
    shutil.copyfile(LIB / "cic_compensation.mem", tmp_path / "cic_compensation.mem")
    if case == "fir":
        write_vectors(tmp_path / "vectors.txt", rows)
    top = f"compensation_{case}_tb"
    sources = sorted(LIB.glob("b210_cic_compensation*.v"))
    flags = []
    if case == "ddc":
        # Only exercise the settings and compensation path. The vendor
        # datapath is covered by the assembled XSim test.
        sources.extend((LIB / "ddc_chain.v", LIB / "b210_wideband_fir.v", LIB.parent / "control/setting_reg.v"))
        flags = ["-i"]
    subprocess.run([
        "iverilog", "-g2012", *flags, "-s", top, "-o", "sim",
        *sources, ROOT / f"tests/rtl/{top}.sv",
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "sim"], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert marker in result.stdout
