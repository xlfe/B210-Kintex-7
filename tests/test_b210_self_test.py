import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import b210_self_test


@pytest.mark.parametrize(("build_id", "locked", "clock", "expected"), [
    (1, True, True, {"identity": "pass", "gnss": "pass", "clock": "pass"}),
    (2, True, True, {"identity": "fail", "gnss": "not-run", "clock": "not-run"}),
    (1, False, False, {"identity": "pass", "gnss": "fail", "clock": "fail"}),
])
def test_probe_combines_identity_gnss_and_clock(tmp_path, monkeypatch,
                                               build_id, locked, clock, expected):
    radio = Mock()
    radio.get_mboard_sensor_names.return_value = ["gps_locked"]
    radio.get_mboard_sensor.return_value.to_bool.return_value = locked
    registers = radio.get_user_settings_iface.return_value

    def read(addr):
        return {8: 0x4232314B00010000, 16: 257, 24: build_id}[addr]

    registers.peek64.side_effect = read
    measurement = Mock(return_value={"estimates": {"radio": {}} if clock else None})
    monkeypatch.setattr(b210_self_test, "measure_device_clocks", measurement)
    uhd = SimpleNamespace(__version__="simulated", usrp=SimpleNamespace(MultiUSRP=Mock(return_value=radio)))
    args = SimpleNamespace(serial="test", fpga=tmp_path / "image.bin",
                           expect_build_id="0000000000000001", intervals=3,
                           clock_timeout=10, pps_edge_bound_ns=15)
    report = b210_self_test.probe(uhd, args)
    assert {name: report[name]["status"] for name in expected} == expected
    assert measurement.call_count == (build_id == 1)
    radio.get_tx_stream.assert_not_called()
    radio.get_rx_stream.assert_not_called()


@pytest.mark.parametrize(("codec_passes", "codec_failures", "exit_code"), [
    (2, 0, 0), (1, 0, 2), (2, 1, 1), (0, 0, 2),
])
def test_requires_explicit_uhd_loopback_evidence(tmp_path, codec_passes, codec_failures, exit_code):
    log = ("Register loopback test passed\n" * 2 + "CODEC loopback test passed.\n" * codec_passes
           + "CODEC loopback test failed!\n" * codec_failures)
    result = {name: {"status": "pass"} for name in ("device_open", "identity", "gnss", "clock")}
    path = tmp_path / "report.json"
    assert b210_self_test.summarise(result, log, path) == exit_code
    report = json.loads(path.read_text())
    assert report["codec_loopback"]["pass_records"] == codec_passes
    assert report["register_loopback"]["status"] == "pass"


def test_cli_preserves_worker_log_and_incomplete_result(tmp_path, monkeypatch):
    import hashlib
    import subprocess

    (tmp_path / "uhd.py").write_text("""
import os
from pathlib import Path
from types import SimpleNamespace

__version__ = "subprocess-mock"

class Radio:
    def __init__(self, args):
        assert args.endswith(",fw=" + os.environ["TEST_FX3_PATH"])
        assert ("enable_user_regs" in args) == (os.environ.get("TEST_RELEASE_CONTROL") != "1")
        Path(os.environ["UHD_LOG_FILE"]).write_text(
            "Register loopback test passed\\nCODEC loopback test passed.\\n" * 2)

    def get_user_settings_iface(self, channel):
        values = {8: 0x4232314B00010000, 16: 1, 24: 1}
        return SimpleNamespace(peek64=values.__getitem__)

    def get_mboard_sensor_names(self, channel):
        return []

usrp = SimpleNamespace(MultiUSRP=Radio)
""")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    image = tmp_path / "image.bin"
    image.write_bytes(b"test image")
    fx3 = tmp_path / "fx3.hex"
    fx3.write_bytes(b"test firmware")
    monkeypatch.setenv("TEST_FX3_PATH", str(fx3))
    output = tmp_path / "run"
    script = Path(b210_self_test.__file__)
    args = [
        sys.executable, str(script), str(output), "--fpga", str(image),
        "--fx3", str(fx3), "--serial", "test", "--expect-build-id", "0000000000000001",
        "--pps-edge-bound-ns", "15", "--expect-image-sha256",
    ]
    wrong = subprocess.run([*args, "0" * 64], capture_output=True, text=True)
    assert wrong.returncode == 2 and not output.exists()
    assert "expected SHA-256" in wrong.stderr
    expected = hashlib.sha256(image.read_bytes()).hexdigest()
    run = subprocess.run([*args, expected], check=False)
    assert run.returncode == 2
    report = json.loads((output / "self-test.json").read_text())
    assert report["status"] == "incomplete"
    assert report["fx3_requested"]["sha256"] == hashlib.sha256(fx3.read_bytes()).hexdigest()
    assert report["codec_loopback"]["status"] == "pass"
    assert report["gnss"]["status"] == "not-run"

    monkeypatch.setenv("TEST_RELEASE_CONTROL", "1")
    control = tmp_path / "release"
    command = [sys.executable, str(script), str(control), "--fpga", str(image),
               "--fx3", str(fx3), "--serial", "test", "--release-control",
               "--expect-image-sha256", expected]
    subprocess.run(command, check=True)
    release = json.loads((control / "self-test.json").read_text())
    assert release["release_control"] is True
    assert release["status"] == "pass"
    assert release["register_loopback"]["status"] == "pass"
    assert release["identity"]["status"] == "not-applicable"
