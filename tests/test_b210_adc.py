"""Verify raw converter extrema, saturation and the snapshot client."""

from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from b210_extension import read_adc_snapshot


def test_adc_monitor_rtl(tmp_path):
    rtl = next((ROOT / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire"))
    image = tmp_path / "adc"
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_adc_monitor_tb", "-o", image,
        ROOT / "tests/rtl/b210_adc_monitor_tb.sv", rtl / "lib/control/b210_adc_monitor.v",
    ], check=True)
    result = subprocess.run(["vvp", image], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "B210_ADC_MONITOR_PASS" in result.stdout


def test_adc_snapshot_consistency():
    registers = Mock()
    status = (2 << 32) | 0x17
    registers.peek64.side_effect = [1, (1 << 32) | 1, status,
                                   (2 << 32) | 0xFFFFFFFF, (8 << 32) | 0x7FF800, status]
    data = read_adc_snapshot(registers, {"capabilities": "1f"}, "on")
    assert [call.args for call in registers.poke32.call_args_list] == [(104, 1), (104, 3)]
    assert data["samples"] == 8
    assert data["i"] == {
        "peak": 2048, "rail_count": 0xFFFFFFFF, "rail_seen": True, "rail_count_saturated": True,
    }
    assert data["q"]["peak"] == 2047
    assert data["q"]["rail_count"] == 2


def test_adc_snapshot_rejects_overlapping_snapshot():
    registers = Mock()
    registers.peek64.side_effect = [0, (1 << 32) | 2, 0, 0, (2 << 32) | 2]
    with pytest.raises(ValueError, match="changed"):
        read_adc_snapshot(registers, {"capabilities": "1f"})
