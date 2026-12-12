from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock, call

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from b210_narrowband_control import configure_receiver


def test_host_programs_and_verifies_atomic_receiver_configuration():
    registers = Mock()
    registers.peek64.side_effect = [(17 << 32) | 0xC0000000, (73 << 32) | 3]
    programmed = configure_receiver(registers, {"capabilities": "c001"}, 7, -14e6, 56, 17, phase_seed=7)
    assert programmed.actual_offset_hz == -14e6
    assert registers.poke32.call_args_list == [
        call(368, 0xC0000000), call(372, 7), call(376, 17), call(380, 3),
    ]
    assert registers.peek64.call_args_list == [call(368), call(376)]


def test_host_rejects_out_of_span_and_bad_readback():
    registers = Mock()
    with pytest.raises(ValueError, match="span"):
        configure_receiver(registers, {"capabilities": "8001"}, 0, 28e6, 28, 0)
    registers.poke32.assert_not_called()
    registers.peek64.return_value = 0
    with pytest.raises(RuntimeError, match="did not latch"):
        configure_receiver(registers, {"capabilities": "8001"}, 0, 0, 28, 0)


def test_control_rtl_commits_atomically_and_preserves_other_channels(tmp_path):
    lib = next((ROOT / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib"))
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_narrowband_control_tb", "-o", tmp_path / "control",
        ROOT / "tests/rtl/b210_narrowband_control_tb.sv",
        lib / "dsp/b210_narrowband_control.v", lib / "control/user_settings.v",
    ], check=True)
    sim = subprocess.run(["vvp", tmp_path / "control"], capture_output=True, text=True, check=True)
    assert "C2NB_CONTROL_PASS" in sim.stdout
