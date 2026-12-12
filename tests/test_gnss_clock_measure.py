import pytest

from scripts.gnss_clock_measure import estimate_clock_error


def test_reference_clock_estimate_keeps_uncertainty_terms_separate():
    result = estimate_clock_error([100_000_001, 100_000_003] * 5, 100_000_000,
                                  pps_healthy=True, pps_edge_bound_ns=30)
    assert result["frequency_error_ppb"] == 20
    assert result["one_second_repeatability_ppb"] == pytest.approx(10.54092553)
    assert result["count_quantisation_bound_ppb"] == 1
    assert result["pps_endpoint_bound_ppb"] == 6
    assert result["endpoint_error_bound_ppb"] == 7


def test_clock_error_is_unavailable_without_a_healthy_epoch():
    kwargs = {"nominal_hz": 100_000_000, "pps_edge_bound_ns": 30}
    assert estimate_clock_error([100_000_000], pps_healthy=True, **kwargs) is None
    assert estimate_clock_error([100_000_000] * 5, pps_healthy=False, **kwargs) is None
    with pytest.raises(ValueError, match="invalid PPS interval"):
        estimate_clock_error([100_000_000, 200_000_000], pps_healthy=True, **kwargs)


def test_readback_retries_on_generation_mismatch_and_rejects_unhealthy():
    from unittest.mock import Mock
    from scripts.gnss_clock_measure import read_clock_observations

    def word(edge, value):
        return (edge << 32) | value

    registers = Mock()
    healthy_reference = [word(8, 1), word(8, 100_000_002), word(8, 1)]
    healthy_radio = [2, word(5, 61_440_001), word(5, 0), 2]
    registers.peek64.side_effect = [
        word(7, 1), word(8, 100_000_002), word(8, 1), *healthy_radio,
        *healthy_reference, *healthy_radio,
    ]
    assert read_clock_observations(registers, 61_440_000) == {
        "reference": (8, 100_000_002), "radio": (5, 61_440_001),
    }

    registers.peek64.side_effect = [
        *healthy_reference, 2, word(5, 61_440_001), word(5, 100_000_000), 2,
    ]
    assert read_clock_observations(registers, 61_440_000) is None


def test_collection_discards_unhealthy_and_incomplete_epochs(monkeypatch):
    import time
    from scripts import gnss_clock_measure as model

    def sample(index):
        return {"reference": (index, 100_000_002), "radio": (index + 8, 61_440_001)}

    sequence = iter([sample(1), sample(2), None, sample(3),
                     sample(6), sample(6), sample(7), sample(8)])
    monkeypatch.setattr(model, "read_clock_observations", lambda *args: next(sequence))
    monkeypatch.setattr(time, "sleep", lambda _: None)
    assert model.collect_clock_counts(None, 61_440_000, 3, 2) == {
        "reference": [(6, 100_000_002), (7, 100_000_002), (8, 100_000_002)],
        "radio": [(14, 61_440_001), (15, 61_440_001), (16, 61_440_001)],
    }


def test_reference_pps_counter_rtl(tmp_path):
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[1]
    lib = next((root / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib"))
    output = tmp_path / "sim"
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_reference_pps_tb", "-o", output,
        lib / "timing/b210_reference_pps.v", lib / "timing/b210_pps.v",
        lib / "control/synchronizer.v", lib / "control/synchronizer_impl.v",
        root / "tests/rtl/b210_reference_pps_tb.sv",
    ], check=True)
    result = subprocess.run(["vvp", output], text=True, capture_output=True, check=True)
    assert "C1A_REFERENCE_PPS_PASS" in result.stdout
