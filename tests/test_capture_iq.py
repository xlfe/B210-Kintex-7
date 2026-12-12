import json
from hashlib import sha256
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from capture_iq import main, receive
from receiver_measure import compare_dc


def stream_types():
    return SimpleNamespace(
        StreamMode=SimpleNamespace(start_cont="start", stop_cont="stop"),
        StreamCMD=lambda mode: SimpleNamespace(mode=mode),
        RXMetadata=SimpleNamespace,
        RXMetadataErrorCode=SimpleNamespace(none="none", overflow="overflow"),
    )


@pytest.mark.parametrize("interrupted", [False, True])
def test_receive_records_gap_at_next_stored_sample(tmp_path, interrupted):
    class Stream:
        def __init__(self):
            self.commands = []
            self.blocks = iter([(10, [1j, 2j]), (None, []), (15, [3j, 4j])])

        def issue_stream_cmd(self, cmd):
            self.commands.append(cmd.mode)

        def recv(self, buffer, metadata, timeout):
            tick, samples = next(self.blocks)
            if interrupted and tick == 15:
                raise KeyboardInterrupt
            metadata.error_code = "none" if samples else "overflow"
            metadata.out_of_sequence = not samples
            metadata.has_time_spec = tick is not None
            metadata.time_spec = SimpleNamespace(to_ticks=lambda rate: tick)
            buffer[0, :len(samples)] = samples
            return len(samples)

    stream = Stream()
    path = tmp_path / "capture.iq"
    with path.open("wb") as output:
        result = receive(stream, stream_types(), output, 4, 1e6)
    assert result["requested_sample_count"] == 4
    assert result["overflow_events"] == [{"sample_index": 2, "out_of_sequence": True}]
    if interrupted:
        assert result["capture_errors"] == ["KeyboardInterrupt"]
        assert result["sample_count"] == 2
        assert result["discontinuities"] == []
        assert np.fromfile(path, dtype="<c8").tolist() == [1j, 2j]
    else:
        assert result["capture_errors"] == []
        assert result["sample_count"] == 4
        assert result["discontinuities"] == [2]
        assert np.fromfile(path, dtype="<c8").tolist() == [1j, 2j, 3j, 4j]
    assert stream.commands == ["start", "stop"]


@pytest.mark.parametrize("wideband", [False, True])
def test_capture_sidecar_runs_through_dc_comparison(tmp_path, monkeypatch, wideband):
    def recv(buffer, metadata, timeout):
        metadata.error_code = "none"
        metadata.has_time_spec = True
        metadata.time_spec = SimpleNamespace(to_ticks=lambda rate: 0)
        buffer[0, :] = amplitude + 0j
        return buffer.shape[1]

    radio = Mock()
    radio.set_rx_freq.return_value = SimpleNamespace(actual_rf_freq=101e6, actual_dsp_freq=1e6)
    radio.get_rx_freq.return_value = 100e6
    radio.get_rx_rate.return_value = 56e6
    radio.get_rx_gain.return_value = 20
    radio.get_rx_bandwidth.return_value = 56e6
    radio.get_clock_source.return_value = "internal"
    radio.get_master_clock_rate.return_value = 56e6
    radio.get_rx_antenna.return_value = "RX2"
    radio.get_rx_stream.return_value.recv.side_effect = recv
    types = stream_types()
    types.TuneRequest = Mock()
    uhd = SimpleNamespace(
        types=types, __version__="simulated",
        usrp=SimpleNamespace(MultiUSRP=Mock(return_value=radio), StreamArgs=Mock()),
    )
    monkeypatch.setitem(sys.modules, "uhd", uhd)
    paths = []
    firmware = tmp_path / "fx3.hex"
    firmware.write_bytes(b"firmware fixture")
    for name, amplitude in (("baseline", 0.25), ("candidate", 0.125)):
        image = tmp_path / f"{name}.bin"
        image.write_text(name)
        output = tmp_path / name
        extension_args = []
        device_args = f"type=b200,serial=test-serial,fpga={image},fw={firmware}"
        on = name == "candidate"
        if wideband:
            extension_args = ["--wideband-rx", "on" if on else "off",
                              "--expect-build-id", "0000000000000001"]
            device_args += ",enable_user_regs,master_clock_rate=56000000"
            registers = radio.get_user_settings_iface.return_value
            registers.peek64.side_effect = {8: 0x4232314B0001000D, 16: 8193, 24: 1,
                                            200: 3 if on else 0}.__getitem__
            registers.poke32.reset_mock()
            radio.set_rx_rate.reset_mock()
            def open_stream(_):
                registers.poke32.assert_called_once_with(200, int(on))
                return radio.get_rx_stream.return_value

            radio.get_rx_stream.side_effect = open_stream
        monkeypatch.setattr(sys, "argv", [
            "capture_iq.py", str(output), "--fpga", str(image), "--serial", "test-serial",
            "--fx3", str(firmware), "--stimulus-id", "test-tone", "--samples", "1024", "--rate", "56000000",
            "--frequency", "100000000", "--lo-offset", "1000000", "--gain", "20",
            "--bandwidth", "56000000", "--dc-tracking", "off", *extension_args,
        ])
        main()
        uhd.usrp.MultiUSRP.assert_called_with(device_args)
        metadata = json.loads((output / "capture.json").read_text())
        assert metadata["fx3_requested_sha256"] == sha256(firmware.read_bytes()).hexdigest()
        if wideband:
            radio.set_rx_rate.assert_called_once_with(56e6, 0)
            assert radio.mock_calls.index(("set_rx_rate", (56e6, 0), {})) < radio.mock_calls.index(
                ("get_user_settings_iface().poke32", (200, int(on)), {}),
            )
            sidecar = json.loads((output / "capture.json").read_text())
            assert sidecar["fpga_build_id"] == "0000000000000001"
            assert sidecar["wideband_rx"] == {
                "requested": on, "active": on, "added_pipeline_radio_clocks": 7 if on else 0,
                "group_delay_output_samples": 16 if on else 0,
            }
            radio.reset_mock()
        paths.extend([output / "capture.iq", output / "capture.json"])

    types.TuneRequest.assert_called_with(100e6, 1e6)
    if not wideband:
        radio.set_rx_dc_offset.assert_called_with(enb=False, chan=0)
    result = compare_dc(paths, 0)
    assert result["magnitude_reduction_percent"] == 50
    assert result["baseline_metadata"]["actual_rf_frequency_hz"] == 101e6
    assert result["baseline_metadata"]["fpga_sha256"] != result["candidate_metadata"]["fpga_sha256"]


def test_cic_pairs_use_one_device_and_stop_between_modes(tmp_path):
    from capture_iq import capture_cic_pairs

    actions = []
    radio = Mock()
    stream = radio.get_rx_stream.return_value
    stream.issue_stream_cmd.side_effect = lambda command: actions.append(command.mode)

    def recv(buffer, metadata, timeout):
        metadata.error_code = "none"
        metadata.has_time_spec = True
        metadata.time_spec = SimpleNamespace(to_ticks=lambda rate: 0)
        buffer[0, :] = 0.25 + 0j
        return buffer.shape[1]

    stream.recv.side_effect = recv
    registers = Mock()
    registers.poke32.side_effect = lambda address, value: actions.append(value)
    registers.peek64.side_effect = lambda address: actions[-1]
    output = tmp_path / "pairs"
    capture_cic_pairs(radio, SimpleNamespace(types=stream_types()), Mock(), output,
                      {"fpga_sha256": "same"}, 64, 8e6, registers,
                      {"build_id": "1234567890abcdef", "capabilities": "20"}, 3, 210)

    order = json.loads((output / "capture-order.json").read_text())["order"]
    assert len(order) == 6
    assert radio.get_rx_stream.call_count == 6
    expected = []
    for entry in order:
        expected.extend([int(entry["mode"] == "rne"), "start", "stop"])
        sidecar = json.loads((output / entry["directory"] / "capture.json").read_text())
        assert sidecar["rx_cic_mode"] == entry["mode"]
        assert sidecar["fpga_sha256"] == "same"
        assert sidecar["sample_count"] == 64
    assert actions == expected


@pytest.mark.parametrize("adc_enabled", [False, True])
def test_capture_adc_sidecar_runs_through_dc_comparison(tmp_path, monkeypatch, adc_enabled):
    def recv(buffer, metadata, timeout):
        metadata.error_code = "none"
        metadata.has_time_spec = True
        metadata.time_spec = SimpleNamespace(to_ticks=lambda rate: 0)
        buffer[0, :] = amplitude + 0j
        return buffer.shape[1]

    radio = Mock()
    radio.set_rx_freq.return_value = SimpleNamespace(actual_rf_freq=101e6, actual_dsp_freq=1e6)
    radio.get_rx_freq.return_value = 100e6
    radio.get_rx_rate.return_value = 56e6
    radio.get_rx_gain.return_value = 20
    radio.get_rx_bandwidth.return_value = 56e6
    radio.get_clock_source.return_value = "internal"
    radio.get_master_clock_rate.return_value = 56e6
    radio.get_rx_antenna.return_value = "RX2"
    radio.get_rx_stream.return_value.recv.side_effect = recv
    radio.get_time_source.return_value = "external"
    radio.get_time_now.return_value.get_real_secs.return_value = 10
    types = stream_types()
    types.TuneRequest = Mock()
    types.TimeSpec = Mock(side_effect=lambda seconds: seconds)
    uhd = SimpleNamespace(
        types=types, __version__="simulated",
        usrp=SimpleNamespace(MultiUSRP=Mock(return_value=radio), StreamArgs=Mock()),
    )
    monkeypatch.setitem(sys.modules, "uhd", uhd)
    adc = radio.get_user_settings_iface.return_value
    operations = []
    adc.poke32.side_effect = lambda addr, value: operations.append(("adc", addr, value))
    radio.get_rx_stream.return_value.issue_stream_cmd.side_effect = (
        lambda command: operations.append(("stream", command.mode))
    )
    paths = []
    for name, amplitude in (("baseline", 0.25), ("candidate", 0.125)):
        image = tmp_path / f"{name}.bin"
        image.write_text(name)
        output = tmp_path / name
        adc_args = []
        suffix = ""
        if adc_enabled:
            generation = (1 << 32) | 2
            adc.peek64.side_effect = [0x4232314B00010004, 31, 1,
                                      0, 0, 1, 0, 0, generation,
                                      0, (1030 << 32) | 0x200400, generation]
            adc_args = ["--expect-adc-build-id", "0000000000000001"]
            suffix = ",enable_user_regs"
        operations.clear()
        monkeypatch.setattr(sys, "argv", [
            "capture_iq.py", str(output), "--fpga", str(image), "--serial", "test-serial",
            "--stimulus-id", "test-tone", "--samples", "1024", "--rate", "56000000",
            "--frequency", "100000000", "--lo-offset", "1000000", "--gain", "20",
            "--bandwidth", "56000000", "--dc-tracking", "off", *adc_args,
            "--time-source", "external", "--start-time", "13",
        ])
        main()
        uhd.usrp.MultiUSRP.assert_called_with(f"type=b200,serial=test-serial,fpga={image}{suffix}")
        if adc_enabled:
            assert operations == [
                ("adc", 104, 0), ("adc", 104, 2), ("adc", 104, 1), ("stream", "start"),
                ("stream", "stop"), ("adc", 104, 0), ("adc", 104, 3),
            ]
            telemetry = json.loads((output / "capture.json").read_text())["adc_telemetry"]
            assert telemetry["samples"] == 1030
            assert telemetry["i"]["peak"] == 1024
            assert telemetry["q"]["peak"] == 512
            assert telemetry["disable_confirmed_monotonic_ns"] >= telemetry["enable_requested_monotonic_ns"]
        else:
            assert operations == [("stream", "start"), ("stream", "stop")]
        paths.extend([output / "capture.iq", output / "capture.json"])

    types.TuneRequest.assert_called_with(100e6, 1e6)
    radio.set_rx_dc_offset.assert_called_with(enb=False, chan=0)
    radio.set_time_source.assert_called_with("external")
    first_command = radio.get_rx_stream.return_value.issue_stream_cmd.call_args_list[0].args[0]
    assert not first_command.stream_now
    assert first_command.time_spec == 13
    assert radio.get_rx_stream.return_value.recv.call_args.args[2] == 4
    result = compare_dc(paths, 0)
    assert result["magnitude_reduction_percent"] == 50
    assert result["baseline_metadata"]["actual_rf_frequency_hz"] == 101e6
    assert result["baseline_metadata"]["first_device_sample_tick"] == 0
    assert result["baseline_metadata"]["fpga_sha256"] != result["candidate_metadata"]["fpga_sha256"]


@pytest.mark.parametrize(("wideband", "adc"), [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize("healthy", [True, False])
def test_capture_uses_fresh_clock_measurement(tmp_path, monkeypatch, healthy, wideband, adc):
    radio = Mock()
    radio.get_master_clock_rate.return_value = 56e6
    radio.get_rx_rate.return_value = 56e6
    radio.get_rx_freq.return_value = 100e6
    radio.get_rx_gain.return_value = 20
    radio.get_rx_bandwidth.return_value = 40e6
    radio.get_clock_source.return_value = "internal"
    radio.get_rx_antenna.return_value = "RX2"
    radio.set_rx_freq.return_value = SimpleNamespace(actual_rf_freq=101e6, actual_dsp_freq=1e6)
    registers = radio.get_user_settings_iface.return_value
    snapshot = (1 << 32) | 2
    states = iter([0, 0, 1, 0, 0, snapshot, snapshot])
    values = {
        8: 0x4232314B0001000D if wideband else 0x4232314B00010008,
        16: 257 | (8192 if wideband else 0) | (16 if adc else 0),
        24: 1,
        200: 3,
        112: 0,
        120: (1030 << 32) | 0x200400,
    }
    registers.peek64.side_effect = lambda address: next(states) if address == 104 else values[address]
    observation = {
        "status": "ok" if healthy else "unavailable",
        "estimates": {
            "reference": {"frequency_error_ppb": 1000},
            "radio": {"frequency_error_ppb": 2000, "nominal_hz": 56e6},
        } if healthy else None,
    }

    def measure(interface, nominal_hz, intervals, timeout, edge_bound):
        assert (interface, nominal_hz, intervals, timeout, edge_bound) == (
            registers, 56e6, 2, 10, 20,
        )
        radio.set_clock_source.assert_called_once_with("internal")
        radio.set_rx_rate.assert_called_once_with(56e6, 0)
        radio.set_rx_freq.assert_not_called()
        return observation

    ticks = Mock(return_value=0)

    def recv(buffer, metadata, timeout):
        metadata.error_code = "none"
        metadata.has_time_spec = True
        metadata.time_spec = SimpleNamespace(to_ticks=ticks)
        buffer[0, :] = 0.25
        return buffer.shape[1]

    radio.get_rx_stream.return_value.recv.side_effect = recv
    types = stream_types()
    types.TuneRequest = Mock(side_effect=lambda *args: SimpleNamespace(args=args))
    types.TuneRequestPolicy = SimpleNamespace(manual="manual", none="none")
    uhd = SimpleNamespace(
        types=types, __version__="simulated",
        usrp=SimpleNamespace(MultiUSRP=Mock(return_value=radio), StreamArgs=Mock()),
    )
    monkeypatch.setitem(sys.modules, "uhd", uhd)
    monkeypatch.setattr("capture_iq.measure_device_clocks", measure)
    image = tmp_path / "image.bin"
    image.write_bytes(b"test")
    output = tmp_path / "capture"
    profile_args = ["--wideband-rx", "on", "--expect-build-id", "0000000000000001"] if wideband else []
    adc_args = ["--expect-adc-build-id", "0000000000000001"] if adc else []
    monkeypatch.setattr(sys, "argv", [
        "capture_iq.py", str(output), "--fpga", str(image), "--serial", "test-serial",
        "--stimulus-id", "test-tone", "--samples", "16", "--rate", "56000000",
        "--frequency", "100000000", "--lo-offset", "1000000", "--gain", "20",
        "--bandwidth", "40000000", "--clock-correction-build-id", "0000000000000001",
        "--clock-correction-intervals", "2", "--clock-correction-timeout", "10",
        "--pps-edge-bound-ns", "20", *profile_args, *adc_args,
    ])
    main()
    device_args = f"type=b200,serial=test-serial,fpga={image},enable_user_regs"
    if wideband:
        device_args += ",master_clock_rate=56000000"
    uhd.usrp.MultiUSRP.assert_called_once_with(device_args)
    metadata = json.loads((output / "capture.json").read_text())
    if wideband:
        assert metadata["wideband_rx"]["active"] is True
    if adc:
        assert metadata["adc_telemetry"]["samples"] == 1030
        assert metadata["adc_telemetry"]["i"]["peak"] == 1024
        assert metadata["adc_telemetry"]["q"]["peak"] == 512
    recorded = metadata["clock_correction"]
    assert recorded["measurement"] == observation
    assert recorded["tuning"]["correction_applied"] is healthy
    assert metadata["sample_rate_hz"] == 56e6
    ticks.assert_called_with(56e6)
    if healthy:
        rf, dsp = [call.args[0] for call in radio.set_rx_freq.call_args_list]
        assert (rf.rf_freq_policy, rf.dsp_freq_policy) == ("manual", "none")
        assert (dsp.rf_freq_policy, dsp.dsp_freq_policy) == ("none", "manual")
        assert rf.rf_freq == pytest.approx(101e6 / 1.000001)
        assert dsp.dsp_freq == pytest.approx((101e6 * 1.000001 - 100e6) / 1.000002)
        assert recorded["tuning"]["estimated_sample_rate_hz"] == pytest.approx(56_000_112)
    else:
        types.TuneRequest.assert_called_once_with(100e6, 1e6)
        assert recorded["tuning"]["estimated_sample_rate_hz"] is None


@pytest.mark.parametrize("mismatch", [False, True])
def test_dual_channel_capture_layout_and_gaps(tmp_path, monkeypatch, mismatch):
    from offline_measure import capture_blocks

    supplied = iter([
        (100, [[1 + 2j, 3 + 4j], [5 + 6j, 7 + 8j]]),
        (103, [[9 + 10j], [11 + 12j]]),
    ])

    def recv(buffer, metadata, timeout):
        assert buffer.flags.c_contiguous
        tick, samples = next(supplied)
        count = len(samples[0])
        metadata.error_code = "none"
        metadata.has_time_spec = True
        metadata.time_spec = SimpleNamespace(to_ticks=lambda rate: tick)
        buffer[:, :count] = samples
        return count

    radio = Mock()
    radio.get_rx_rate.side_effect = lambda rx: 1e6 + (1 if mismatch and rx == 1 else 0)
    radio.set_rx_freq.return_value = SimpleNamespace(actual_rf_freq=100e6, actual_dsp_freq=0)
    radio.get_rx_freq.return_value = 100e6
    radio.get_rx_gain.side_effect = lambda rx: 18 + rx
    radio.get_rx_bandwidth.return_value = 1e6
    radio.get_clock_source.return_value = "internal"
    radio.get_master_clock_rate.return_value = 32e6
    radio.get_rx_antenna.return_value = "RX2"
    class StreamWithInfo(Mock):
        def get_stream_info(self, index):
            settings = {"cpu_format": "fc32", "otw_format": "sc16", "sid": str(144 + index)}
            return SimpleNamespace(to_dict=lambda: settings)

    stream = StreamWithInfo()
    stream.recv.side_effect = recv
    radio.get_rx_stream.return_value = stream
    types = stream_types()
    types.TuneRequest = Mock()
    uhd = SimpleNamespace(
        types=types, __version__="simulated",
        usrp=SimpleNamespace(MultiUSRP=Mock(return_value=radio), StreamArgs=Mock()),
    )
    monkeypatch.setitem(sys.modules, "uhd", uhd)
    image = tmp_path / "fpga.bin"
    image.write_bytes(b"simulated")
    output = tmp_path / "dual"
    monkeypatch.setattr(sys, "argv", [
        "capture_iq.py", str(output), "--fpga", str(image), "--serial", "test",
        "--stimulus-id", "bridge-reference", "--samples", "3", "--rate", "1000000",
        "--frequency", "100000000", "--gain", "18", "--bandwidth", "1000000",
        "--dual-channel",
    ])
    if mismatch:
        with pytest.raises(SystemExit, match="sample_rate_hz"):
            main()
        assert not output.exists()
        radio.get_rx_stream.return_value.issue_stream_cmd.assert_not_called()
        return

    main()
    metadata = json.loads((output / "capture.json").read_text())
    assert uhd.usrp.StreamArgs.return_value.channels == [0, 1]
    assert metadata["device_channels"] == [0, 1]
    assert metadata["rx_stream_info"] == [
        {"stream_index": index, "device_channel": index,
         "info": {"cpu_format": "fc32", "otw_format": "sc16", "sid": str(144 + index)}}
        for index in (0, 1)
    ]
    assert [settings["gain_db"] for settings in metadata["rx_channel_settings"]] == [18, 19]
    assert metadata["first_device_sample_tick"] == 100
    assert metadata["discontinuities"] == [2]
    iq = output / "capture.iq"
    assert np.fromfile(iq, dtype="<c8").tolist() == [
        1 + 2j, 5 + 6j, 3 + 4j, 7 + 8j, 9 + 10j, 11 + 12j,
    ]
    assert [samples.tolist() for _, samples in capture_blocks(iq, metadata, 1, 10)] == [
        [5 + 6j, 7 + 8j], [11 + 12j],
    ]
