import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from b210_extension import main, read_identity


def test_identity_readback_against_rtl(tmp_path):
    lib = next((ROOT / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib"))
    sources = [lib / name for name in (
        "radio_200/radio_legacy.v", "control/user_settings.v", "control/setting_reg.v",
        "control/b210_adc_monitor.v", "dsp/b210_narrowband_control.v",
        "control_200/radio_ctrl_proc.v", "timing/time_compare.v",
    )]
    image = tmp_path / "identity"
    subprocess.run([
        "iverilog", "-g2012", "-i", "-s", "b210_identity_tb",
        "-o", image, ROOT / "tests/rtl/b210_identity_tb.sv", *sources,
    ], check=True)
    result = subprocess.run(["vvp", image], check=True, capture_output=True, text=True)
    assert "B210_IDENTITY_PASS" in result.stdout


@pytest.mark.parametrize(("register_data", "error"), [
    ({8: 0}, "No B210"),
    ({8: 0x4232314B00020000}, "Unsupported"),
    ({8: 0x4232314B00010000, 16: 0}, "did not advertise"),
    ({8: 0x4232314B00010000, 16: 1, 24: 0}, "no assigned"),
])
def test_read_identity_rejects_invalid_image(register_data, error):
    registers = Mock()
    registers.peek64.side_effect = register_data.__getitem__
    with pytest.raises(ValueError, match=error):
        read_identity(registers)


def test_host_reads_shifted_uhd_addresses():
    registers = Mock()
    registers.peek64.side_effect = {8: 0x4232314B00010000, 16: 1, 24: 0x123456789ABCDEF1}.__getitem__
    assert read_identity(registers) == {
        "abi_major": 1, "abi_minor": 0, "capabilities": "0000000000000001",
        "build_id": "123456789abcdef1",
    }


def test_cli_checks_the_running_id(tmp_path, monkeypatch, capsys):
    image = tmp_path / "f2a.bin"
    image.write_bytes(b"test image")
    radio = Mock()
    radio.get_user_settings_iface.return_value.peek64.side_effect = {
        8: 0x4232314B00010000, 16: 1, 24: 0x123456789ABCDEF1,
    }.__getitem__
    make = Mock(return_value=radio)
    monkeypatch.setitem(sys.modules, "uhd", SimpleNamespace(
        usrp=SimpleNamespace(MultiUSRP=make), __version__="test",
    ))
    args = ["b210_extension.py", "--serial", "test-radio", "--fpga", str(image), "--channel", "1"]
    monkeypatch.setattr(sys, "argv", [*args, "--expect-build-id", "123456789ABCDEF1"])
    main()
    make.assert_called_once_with(f"type=b200,serial=test-radio,fpga={image},enable_user_regs")
    radio.get_user_settings_iface.assert_called_once_with(1)
    data = json.loads(capsys.readouterr().out)
    assert data["build_id"] == "123456789abcdef1"
    assert data["selected_fpga"]["path"] == str(image)
    monkeypatch.setattr(sys, "argv", [*args, "--expect-build-id", "123456789abcdef0"])
    with pytest.raises(SystemExit, match="Running image ID"):
        main()


def test_rx_pattern_requires_capability_and_checks_readback():
    from b210_extension import set_rx_pattern

    registers = Mock()
    with pytest.raises(ValueError, match="does not advertise"):
        set_rx_pattern(registers, {"capabilities": "01"}, "tone")
    registers.poke32.assert_not_called()

    registers.peek64.return_value = 3
    set_rx_pattern(registers, {"capabilities": "03"}, "tone")
    registers.poke32.assert_called_once_with(32, 3)
    registers.peek64.assert_called_once_with(32)
    with pytest.raises(ValueError, match="readback"):
        set_rx_pattern(registers, {"capabilities": "03"}, "off")


def test_tx_output_mode_requires_capability_and_checks_readback():
    from b210_extension import set_tx_output_mode

    registers = Mock()
    with pytest.raises(ValueError, match="does not advertise"):
        set_tx_output_mode(registers, {"capabilities": "0401"}, "rne")
    registers.poke32.assert_not_called()

    registers.peek64.return_value = 1
    set_tx_output_mode(registers, {"capabilities": "0801"}, "rne")
    registers.poke32.assert_called_once_with(184, 1)
    registers.peek64.assert_called_once_with(184)
    with pytest.raises(ValueError, match="Stop TX"):
        set_tx_output_mode(registers, {"capabilities": "0801"}, "vendor")


def test_cic_compensation_reports_requested_and_active_state():
    from b210_extension import set_cic_compensation

    registers = Mock()
    with pytest.raises(ValueError, match="does not advertise"):
        set_cic_compensation(registers, {"capabilities": "0801"}, True)
    registers.poke32.assert_not_called()

    for status, active in ((1, False), (3, True)):
        registers.peek64.return_value = status
        assert set_cic_compensation(registers, {"capabilities": "1001"}, True) == {
            "requested": True, "active": active,
        }
    registers.poke32.assert_called_with(192, 1)
    registers.peek64.assert_called_with(192)
    with pytest.raises(ValueError, match="Stop RX"):
        set_cic_compensation(registers, {"capabilities": "1001"}, False)


def test_wideband_reports_requested_and_active_state():
    from b210_extension import set_wideband_rx

    registers = Mock()
    with pytest.raises(ValueError, match="does not advertise"):
        set_wideband_rx(registers, {"capabilities": "1001"}, True)
    registers.poke32.assert_not_called()
    for status, active in ((1, False), (3, True)):
        registers.peek64.return_value = status
        assert set_wideband_rx(registers, {"capabilities": "2001"}, True) == {
            "requested": True, "active": active,
        }
    registers.poke32.assert_called_with(200, 1)
    registers.peek64.assert_called_with(200)
