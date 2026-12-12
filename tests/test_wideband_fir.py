"""Check the standalone D4 wideband bank and its pipelined RTL."""

from fractions import Fraction
import json
from pathlib import Path
from random import Random
import subprocess
import sys

import numpy as np
from scipy.signal import freqz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from filter_experiment import PASS_EDGE, STOP_EDGE, db, quantise_taps, wideband_metrics, wideband_taps

BANK = ROOT / "tests/fixtures/d4/wideband-bank.json"
LIMIT = 1 << 23
SCALE = 1 << 15


def test_wideband_bank():
    bank = json.loads(BANK.read_text())
    floating = wideband_taps()
    taps = quantise_taps(floating / floating.sum())
    taps[16] += SCALE - taps.sum()
    assert taps.tolist() == bank["signed_integer_taps"] == taps[::-1].tolist()
    assert taps.sum() == SCALE
    frequency = np.unique(np.r_[np.linspace(0, 0.5, 32769), PASS_EDGE, STOP_EDGE])
    _, gain = freqz(taps / SCALE, worN=2 * np.pi * frequency)
    metrics = wideband_metrics(frequency, db(gain))
    assert metrics["passband_ripple_db"] <= 0.177
    assert metrics["stopband_rejection_db_relative_to_dc"] >= 39.3


def test_wideband_fir_codes_and_valid(tmp_path):
    taps = json.loads(BANK.read_text())["signed_integer_taps"]
    random = Random(210)
    rails = [LIMIT - 1 if tap >= 0 else -LIMIT for tap in taps]
    bursts = (
        [SCALE] + [0] * 32, rails, [-v - 1 for v in rails],
        [random.randrange(-LIMIT, LIMIT) for _ in range(8192)],
    )
    with (tmp_path / "vectors.txt").open("w") as output:
        for burst in bursts:
            history = [0] * 33
            output.write("1 0 000000 000000\n")
            for i, sample in enumerate(burst):
                if i % 13 == 9:
                    output.write("0 0 123456 000000\n")
                history = [sample, *history[:-1]]
                accumulator = sum(code * tap for code, tap in zip(history, taps, strict=True))
                rounded = max(-LIMIT, min(LIMIT - 1, round(Fraction(accumulator, SCALE))))
                output.write(f"0 1 {sample & 0xffffff:06x} {rounded & 0xffffff:06x}\n")
            output.write("0 0 000000 000000\n" * 6)
    subprocess.run([
        "iverilog", "-g2012", "-s", "wideband_tb", "-o", "sim", ROOT / "tests/rtl/wideband_tb.sv",
        next((ROOT / "fpga").rglob("b210_wideband_fir.v")),
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "sim"], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WIDEBAND_FIR_PASS 8291 samples" in result.stdout
