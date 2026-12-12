from pathlib import Path
from random import Random
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
DSP = next((ROOT / "fpga").glob("*.srcs/**/dsp/b210_spectrum_fft.v")).parent
sys.path.insert(0, str(ROOT / "scripts"))
from spectrum_coefficients import write_tables
from spectrum_reference import SpectrumAccumulator, SpectrumFFT


@pytest.mark.parametrize(("log_n", "frames", "average_log2"), [
    (3, 32, 0), (10, 20, 0), (3, 32, 2), (10, 24, 2), (3, 1050, 9),
])
def test_continuous_spectrum_fft(tmp_path, log_n, frames, average_log2):
    fft = SpectrumFFT(1 << log_n)
    write_tables(fft, tmp_path)
    random = Random(210)
    tick = 2**64 - 9
    accumulator = SpectrumAccumulator(1 << average_log2, bins=fft.size)
    reports = 0
    with (tmp_path / "inputs.txt").open("w") as inputs, (tmp_path / "expected.txt").open("w") as expected:
        for n in range(frames):
            if n in (4, 11):
                inputs.write("0 0 0 0 0\n" * 5)
                tick = (tick + 5) % 2**64
            if average_log2 == 2:
                tag = 0x81000000 + n // 9
            else:
                tag = 0x81000000 if average_log2 else 0x81000000 + n
            samples = [(random.randrange(-2048, 2048), random.randrange(-2048, 2048))
                       for _ in range(fft.size)]
            if n == 0:
                samples = [(2047, -2048)] + [(0, 0)] * (fft.size - 1)
            frame = fft.frame(samples, tick=tick, tag=tag)
            for i, q in samples:
                inputs.write(f"1 {i & 0xfff:x} {q & 0xfff:x} {tick:x} {tag:x}\n")
                tick = (tick + 1) % 2**64
            report = accumulator.push(frame)
            if report is None:
                continue
            reports += 1
            meta = (report["tick"] << 34) | (report["tag"] << 2) | (int(report["adc_at_rail"]) << 1)
            meta |= int(report["arithmetic_overflow"])
            for k, (mean, peak) in enumerate(zip(report["mean_power"], report["peak_power"], strict=True)):
                expected.write(f"{k:x} {mean:x} {peak:x} {meta:x}\n")
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_spectrum_fft_tb",
        f"-Pb210_spectrum_fft_tb.LOG_N={log_n}", f"-Pb210_spectrum_fft_tb.REPORTS={reports}",
        f"-Pb210_spectrum_fft_tb.AVERAGE_LOG2={average_log2}", "-o", "sim",
        *sorted(DSP.glob("b210_spectrum_*.v")), ROOT / "tests/rtl/b210_spectrum_fft_tb.sv",
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "sim"], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"SPECTRUM_FFT_PASS bins={reports * fft.size}" in result.stdout
