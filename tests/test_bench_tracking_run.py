import json
from pathlib import Path
import sys

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import bench_tracking_run as runner
from bench_tracking import measure
from offline_measure import fingerprint


def make_plan(root):
    (root / "tone.json").write_text(json.dumps({
        "kind": "tone", "sample_count": 4096, "sample_rate_hz": 1000000,
        "offsets_hz": [11000], "amplitude_fs": 0.25,
    }))
    plan = root / "plan.json"
    plan.write_text(json.dumps({
        "tone": "tone.json", "frequencies_hz": [100000000, 101000000],
        "tx_lead_seconds": 0.002,
        "rx": {"serial": "A", "fpga": "a.bin", "gain": 18, "samples": 321,
               "rate": 1000000, "bandwidth": 1000000},
        "tx": {"serial": "B", "fpga": "b.bin", "gain": 0},
    }))
    return plan


def test_sweep_legs_replay_through_tracking_analysis(tmp_path, monkeypatch):
    plan = make_plan(tmp_path)
    observed = []

    def simulate(args, *, radio):
        centre = args.frequency
        tx = radio == "tx"
        output = args.output
        role = output.parent.parent.name
        observed.append((role, tx, centre, args.start_time))
        output.mkdir()
        if tx:
            assert args.arm
            body = {
                "stimulus": fingerprint(args.stimulus / "stimulus.iq"),
                "fpga_sha256": "b" * 64, "uhd_version": "simulated",
                "device_serial": "B", "device_channel": 0, "sample_rate_hz": 1e6,
                "centre_frequency_hz": centre, "gain_db": 0,
                "clock_source": "external", "time_source": "external",
                "host_samples_accepted": 4096, "requested_sample_count": 4096,
            }
            (output / "transmit.json").write_text(json.dumps(body))
        else:
            amplitudes = {"through": 0.2, "dut": 0.1, "noise": 0.0001}
            signal = amplitudes[role] * np.exp(2j * np.pi * 11000 / 1e6 * np.arange(321))
            signal.astype("<c8").tofile(output / "capture.iq")
            (output / "capture.json").write_text(json.dumps({
                "origin": "hardware", "format": "cf32", "iq_order": "IQ",
                "byte_order": "little", "full_scale": 1, "channels": 1,
                "sample_count": 321, "sample_rate_hz": 1e6, "discontinuities": [],
                "overflow_events": [], "centre_frequency_hz": centre,
                "gain_db": 18, "analogue_bandwidth_hz": 1e6, "antenna": "RX2",
                "clock_source": "external", "stimulus_id": "test-tone",
                "device_serial": "A", "uhd_version": "simulated", "fpga_sha256": "a" * 64,
            }))

    monkeypatch.setattr(runner, "capture", simulate)
    monkeypatch.setattr(runner, "transmit", simulate)
    monkeypatch.setattr(runner, "open_radios", lambda path, rx, tx, role, rate: ["rx", "tx"])
    legs = [tmp_path / role for role in runner.ROLES]
    for role, leg in zip(runner.ROLES, legs):
        runner.run_leg(plan, leg, role, 20, 10, role != "noise")
    assert len(observed) == 10
    assert not any(role == "noise" and tx for role, tx, _, _ in observed)
    assert {(centre, start) for role, tx, centre, start in observed if tx} == {
        (99989000, 20), (100989000, 30),
    }
    assert {(centre, start) for role, tx, centre, start in observed if not tx} == {
        (99989000, 20.002), (100989000, 30.002),
    }
    path = tmp_path / "sweep.json"
    runner.combine(legs, path)
    points = measure(path, 0)["points"]
    assert [p["frequency_hz"] for p in points] == [100000000, 101000000]
    assert all(p["mean_response_db"] == pytest.approx(-6.0206, abs=1e-5) for p in points)


def test_unarmed_and_failed_leg_write_no_completion(tmp_path, monkeypatch):
    plan = make_plan(tmp_path)
    output = tmp_path / "through"
    with pytest.raises(ValueError, match="disarmed"):
        runner.run_leg(plan, output, "through", 20, 10, False)
    assert not output.exists()

    def fail(*args, **kwargs):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(runner, "open_radios", lambda path, rx, tx, role, rate: ["rx", "tx"])
    monkeypatch.setattr(runner, "capture", fail)
    monkeypatch.setattr(runner, "transmit", fail)
    with pytest.raises(RuntimeError, match="simulated failure"):
        runner.run_leg(plan, output, "through", 20, 10, True)
    assert not (output / "leg.json").exists()


def test_radios_open_once_and_share_pps_epoch(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    path = make_plan(tmp_path)
    plan = json.loads(path.read_text())
    radios = [Mock(), Mock()]
    for name, radio in zip(("a.bin", "b.bin"), radios):
        (tmp_path / name).write_bytes(b"image")
        radio.get_time_last_pps.side_effect = [
            SimpleNamespace(get_real_secs=lambda value=tick: value)
            for tick in (10, 11, 0, 0)
        ]
    usrp = Mock(side_effect=radios)
    fake = SimpleNamespace(usrp=SimpleNamespace(MultiUSRP=usrp),
                           types=SimpleNamespace(TimeSpec=lambda seconds: seconds))
    monkeypatch.setitem(sys.modules, "uhd", fake)
    firmware = tmp_path / "fx3.hex"
    firmware.write_bytes(b"firmware fixture")
    assert runner.open_radios(path, plan["rx"], plan["tx"], "through", 1e6, fx3=firmware) == radios
    for device, call in zip((plan["rx"], plan["tx"]), usrp.call_args_list, strict=True):
        assert call.args == (f"type=b200,serial={device['serial']},fpga={tmp_path / device['fpga']},fw={firmware}",)
    assert usrp.call_count == 2
    assert all(radio.set_time_next_pps.call_args.args == (0,) for radio in radios)
    radios[0].set_rx_rate.assert_called_once_with(1e6, 0)
    radios[1].set_tx_rate.assert_called_once_with(1e6, 0)
