from collections import deque
from fractions import Fraction
import json
from pathlib import Path
from random import Random
import subprocess
import sys

import numpy as np
import pytest
from scipy.signal import freqz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dsp_reference import cic_fir_response
from filter_experiment import (
    COEFFICIENT_BITS, FRACTION_BITS, PASS_EDGE, STOP_EDGE,
    compensation_taps, db, quantise_taps, wideband_metrics, wideband_taps,
)


def test_quantised_compensation_sweep():
    grid = np.linspace(0, PASS_EDGE, 1025)
    for rate in range(2, 256):
        taps = quantise_taps(compensation_taps(rate))
        assert len(taps) == 11
        assert np.array_equal(taps, taps[::-1])
        response = db(cic_fir_response(grid, rate, taps=taps / (1 << FRACTION_BITS)))
        assert abs(response[0]) < 0.002
        assert np.ptp(response) < 0.25
    assert np.allclose(cic_fir_response(grid, 1, taps=[2]), 1)


def test_quantised_wideband_reaches_documented_model_targets():
    taps = quantise_taps(wideband_taps())
    assert len(taps) == 33
    assert np.array_equal(taps, taps[::-1])
    frequency = np.unique(np.r_[np.linspace(0, 0.5, 32769), PASS_EDGE, STOP_EDGE])
    _, response = freqz(taps / (1 << FRACTION_BITS), worN=2 * np.pi * frequency)
    metrics = wideband_metrics(frequency, db(response))
    assert metrics["passband_ripple_db"] < 0.177
    assert metrics["stopband_rejection_db_relative_to_dc"] > 39.3


@pytest.mark.parametrize("float_taps", [compensation_taps(7), wideband_taps()], ids=["r7", "wideband"])
def test_candidate_fir_one_cycle_retiming(tmp_path, float_taps):
    taps = [int(value) for value in quantise_taps(float_taps)]
    mask = (1 << COEFFICIENT_BITS) - 1
    (tmp_path / "taps.hex").write_text("".join(f"{tap & mask:x}\n" for tap in taps))
    rng = Random(56)
    history = deque([0] * len(taps), maxlen=len(taps))
    previous = None
    clipped = 0
    with (tmp_path / "stimulus.txt").open("w") as stream:
        for cycle in range(1502):
            reset = cycle in (0, 751)
            valid = cycle in (750, 751) or (
                cycle not in (0, 1501) and (cycle <= len(taps) or rng.randrange(4) != 0)
            )
            if 1 <= cycle <= len(taps):
                sample = 32767 if taps[-cycle] >= 0 else -32768
            else:
                sample = rng.choice([-32768, -1, 0, 1, 32767, rng.randrange(-32768, 32768)])

            current = None
            delayed = None if reset else previous
            if reset:
                history = deque([0] * len(taps), maxlen=len(taps))
            elif valid:
                history.appendleft(sample)
                rounded = round(Fraction(sum(x * tap for x, tap in zip(history, taps)), 1 << FRACTION_BITS))
                current = max(-32768, min(32767, rounded))
                clipped += current != rounded
            stream.write(
                f"{int(reset)} {int(valid)} {sample & 0xffff:x} "
                f"{int(current is not None)} {(current or 0) & 0xffff:x} "
                f"{int(delayed is not None)} {(delayed or 0) & 0xffff:x}\n"
            )
            previous = current
    assert clipped > 0
    subprocess.run(
        ["iverilog", "-g2012", "-s", "candidate_fir_tb",
         f"-Pcandidate_fir_tb.TAPS={len(taps)}", "-o", "sim",
         str(ROOT / "tests/rtl/candidate_fir_tb.sv")],
        cwd=tmp_path, check=True,
    )
    subprocess.run(["vvp", "sim"], cwd=tmp_path, check=True)


def test_supplied_coefficient_bank_replays_exact_fixed_point_response(tmp_path):
    script = ROOT / "scripts/filter_experiment.py"
    generated = tmp_path / "generated"
    replayed = tmp_path / "replayed"
    subprocess.run([sys.executable, str(script), str(generated)], check=True)
    coefficients = generated / "coefficients.json"
    subprocess.run([
        sys.executable, str(script), str(replayed), "--coefficients", str(coefficients),
    ], check=True)
    assert (generated / "cic-compensation.csv").read_bytes() == (
        replayed / "cic-compensation.csv"
    ).read_bytes()
    original = json.loads((generated / "measurements.json").read_text())
    imported = json.loads((replayed / "measurements.json").read_text())
    assert imported["wideband"]["quantised"] == original["wideband"]["quantised"]
    assert imported["wideband"]["floating"] is None
    manifest = json.loads((replayed / "manifest.json").read_text())
    assert manifest["coefficient_input"]["path"] == str(coefficients)
