from fractions import Fraction
from pathlib import Path
import sys

import numpy as np
import pytest
from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dsp_reference import cic_fir_response, round_nearest_even_saturate


def test_integer_rounding_against_exact_rational_oracle():
    for bits in (4, 8, 24):
        limit = 1 << (bits - 1)
        for shift in (0, 1, 2, 5, 28, 40):
            scale = 1 << shift
            for level in (-limit - 1, -limit, -3, -2, -1, 0, 1, 2, 3, limit - 1, limit):
                for offset in (-1, 0, scale // 2 - 1, scale // 2, scale // 2 + 1, scale - 1):
                    value = level * scale + offset
                    expected = max(-limit, min(limit - 1, round(Fraction(value, scale))))
                    assert round_nearest_even_saturate(value, shift, bits) == expected


@pytest.mark.parametrize("simulator", ["icarus", "verilator"])
@pytest.mark.parametrize(("name", "width"), [("cic_dec_shifter", 24), ("cic_int_shifter", 18)])
def test_vendor_cic_width_reduction(tmp_path, monkeypatch, simulator, name, width):
    source = next((ROOT / "fpga").glob("*.srcs/**/dsp/cic_dec_shifter.v"))
    sources = [source] if name == source.stem else [source, source.with_name(f"{name}.v")]
    monkeypatch.syspath_prepend(str(ROOT / "tests" / "cocotb"))
    runner = get_runner(simulator)
    runner.build(
        sources=sources, hdl_toplevel=name,
        parameters={"bw": width}, timescale=("1ns", "1ps"), build_dir=tmp_path,
        build_args=["-Wno-WIDTH"] if simulator == "verilator" else [],
    )
    runner.test(hdl_toplevel=name, test_module="cic_shifter")


def test_cic_shape_and_r1_bypass():
    frequencies = np.array([0, 0.42, 0.5])
    assert np.allclose(cic_fir_response(frequencies, 1, taps=[2]), 1)
    for rate in range(2, 256):
        response = cic_fir_response(frequencies, rate)
        assert response[0] == pytest.approx(1)
        assert 0 < response[2] < response[1] < response[0]
    response = cic_fir_response(frequencies, 7, taps=[0.5, 0.5])
    assert abs(response[2]) < 1e-15
