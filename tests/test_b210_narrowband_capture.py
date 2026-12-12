import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import b210_narrowband_capture as capture
from b210_transport_model import encode_extension
from narrowband_transport import IQ, NarrowbandHeader, pack_narrowband
from offline_measure import CAPTURE_SCHEMA, measure_iq
from b210_route_detections import resolve_anchor
from spectrum_detector import replay
from spectrum_transport import BINS, ReportHeader, pack_report
from test_b210_spectrum_cli import Transport
from jsonschema import validate
import numpy as np
import pytest


@pytest.mark.parametrize(("with_stock", "with_spectrum"), [(False, False), (True, False), (False, True)])
def test_capture_cli_records_two_independent_streams_and_reports_gaps(tmp_path, monkeypatch,
                                                                    with_stock, with_spectrum):
    image = tmp_path / "image.bin"
    image.write_bytes(b"test image")
    output = tmp_path / "capture"
    build_id = "0000000000000001"
    device = Mock()
    device.get_master_clock_rate.return_value = 56e6
    device.set_rx_freq.return_value = SimpleNamespace(actual_rf_freq=100e6)
    device.get_rx_rate.return_value = 1e6
    device.get_rx_freq.return_value = 100e6
    device.get_rx_gain.return_value = 20
    device.get_rx_bandwidth.return_value = 40e6
    device.get_clock_source.return_value = "internal"
    device.get_rx_antenna.return_value = "RX2"
    registers = device.get_user_settings_iface.return_value
    writes = {}

    def write(address, value):
        writes[address] = value

    def read(address):
        if address in (8, 16, 24):
            return {8: 0x4232314B0001000F, 16: 0x8001, 24: 1}[address]
        if address % 16 == 0:
            return writes[address + 8] << 32 | writes[address]
        return writes[address + 4]

    registers.poke32.side_effect = write
    registers.peek64.side_effect = read
    uhd = SimpleNamespace(
        usrp=SimpleNamespace(MultiUSRP=Mock(return_value=device), StreamArgs=Mock()),
        types=SimpleNamespace(
            TuneRequest=float, StreamCMD=lambda mode: SimpleNamespace(mode=mode),
            StreamMode=SimpleNamespace(start_cont="start", stop_cont="stop"),
            RXMetadata=SimpleNamespace,
            RXMetadataErrorCode=SimpleNamespace(none="none", timeout="timeout", overflow="overflow"),
        ), __version__="simulated",
    )
    monkeypatch.setitem(sys.modules, "uhd", uhd)
    monkeypatch.setattr(capture.secrets, "randbits", lambda _: 10)

    old = NarrowbandHeader(0, 0, 56, 9, 0, 4, 0)
    a0 = NarrowbandHeader(0, 0, 56, 10, 2**32 - 1, 2**64 - 7168, 0)
    a1 = NarrowbandHeader(0, 0, 56, 10, 1, 7168, 128)
    b0 = NarrowbandHeader(2, 0, 112, 12, 0, 5, 0)
    b1 = NarrowbandHeader(2, 0, 112, 12, 1, 14341, 0)
    packets = [encode_extension(0, 0, b"C2NB")]
    packets.extend(pack_narrowband(h, slot, [(value, -value)] * 128)
                   for slot, (h, value) in enumerate(((old, 90), (a0, 7), (b0, 8), (a0, 7), (a1, 9), (b1, 10))))
    if with_spectrum:
        spectrum = Mock(channel=0)
        spectrum.status.return_value = {"tag": 10, "enabled": True, "fault": False}
        monkeypatch.setattr(capture, "SpectrumRadio", lambda *args: spectrum)
        stale = ReportHeader(0, 0, 0, 9, 0, 0, 0)
        current = ReportHeader(0, 1, 1024, 10, 0, 0, 0)
        old_parts = list(pack_report(stale, 0, [1] * BINS, [1] * BINS))
        current_parts = list(pack_report(current, len(old_parts), [2] * BINS, [2] * BINS))
        packets[-1:] = old_parts + current_parts[:4] + packets[-1:] + current_parts[4:]
    transport = Transport([] if with_stock else packets)
    stock = device.get_rx_stream.return_value
    if with_stock:
        stock.get_max_num_samps.return_value = 512
        samples = iter((("overflow", 0), ("none", 256)))

        def receive(buffer, metadata, timeout):
            code, count = next(samples)
            metadata.error_code = code
            metadata.has_time_spec = True
            metadata.time_spec = SimpleNamespace(to_ticks=lambda _: 200)
            buffer[:] = 0.25 + 0.125j
            if count:
                transport.packets.extend(packets)
            return count

        def copied_packet(*, pump_idle):
            assert not pump_idle
            return transport.packets.popleft() if transport.packets else None

        stock.recv.side_effect = receive
        transport.read_packet = copied_packet
    monkeypatch.setattr(capture, "DiagnosticStream", lambda _: transport)
    monkeypatch.setattr(sys, "argv", [
        "b210_narrowband_capture.py", str(output), "--serial", "test-radio",
        "--fpga", str(image), "--expect-build-id", build_id, "--frequency", "100000000",
        "--gain", "20", "--receiver", "0:1000000:56", "--receiver", "2:-2000000:112", "--blocks", "2",
        *(["--stock-rate", "1000000"] if with_stock else []),
        *(["--spectrum-reports", "1"] if with_spectrum else []),
    ])
    capture.main()
    assert uhd.usrp.MultiUSRP.call_count == 1
    assert not transport.active and not transport.packets
    assert writes[268] & 1 == 0 and writes[300] & 1 == 0
    run = json.loads((output / "run.json").read_text())
    assert run["blocks_by_receiver"] == {"0": 2, "2": 2}
    assert run["sample_payload_bytes"] == 2048
    assert run["receive_cpu_seconds"] >= 0 and run["payload_bytes_per_second"] > 0
    if with_stock:
        assert run["stock_samples"] == 256 and run["stock_overflows"] == 1
        assert [call.args[0].mode for call in stock.issue_stream_cmd.call_args_list] == ["start", "stop"]
        stock_metadata = json.loads((output / "stock.json").read_text())
        validate(stock_metadata, CAPTURE_SCHEMA)
        assert stock_metadata["overflow_events"] == [{"sample_index": 0}]
        assert stock_metadata["first_sample_tick"] == 200
        _, _, measured_stock = measure_iq(output / "stock.iq", stock_metadata, 0, 128)
        assert measured_stock["sample_count"] == 256
    else:
        device.get_rx_stream.assert_not_called()

    if with_spectrum:
        spectrum.configure.assert_called_once_with(10)
        assert [call.args[0] for call in spectrum.enable.call_args_list] == [True, False]
        saved = json.loads((output / "spectrum.json").read_text())
        assert saved["complete"] and saved["report_count"] == 1
        [report] = saved["reports"]
        assert report["tick"] == 1024 and report["tag"] == 10
        detections = replay(saved)
        narrow = json.loads((output / "receiver-2.json").read_text())
        assert resolve_anchor(detections, narrow, None, None) == (5, 0)
        with pytest.raises(ValueError, match="matching joint"):
            resolve_anchor(detections, {**narrow, "joint_capture_id": "unrelated"}, None, None)

    for channel, values in ((0, (7, 9)), (2, (8, 10))):
        codes = (output / f"receiver-{channel}.iq").read_bytes()
        assert codes == b"".join(IQ.pack(code, -code) * 128 for code in values)
        metadata = json.loads((output / f"receiver-{channel}.json").read_text())
        validate(metadata, CAPTURE_SCHEMA)
        _, _, measured = measure_iq(output / f"receiver-{channel}.iq", metadata, 0, 128)
        assert measured["psd_segments"] == 2
        assert measured["sample_count"] == 256
        assert metadata["complete"] and metadata["sample_count"] == 256
        assert metadata["discontinuities"] == ([128] if channel == 0 else [])
        assert metadata["duplicate_blocks"] == (1 if channel == 0 else 0)
        if channel == 0:
            assert metadata["overflow_events"] == [{
                "sample_index": 128, "expected_tick": 0, "actual_tick": 7168,
                "missing_blocks": 1, "dropped_samples": 128,
            }]


def test_retune_discards_old_epoch_and_keeps_the_other_receiver_running():
    from io import BytesIO

    from narrowband_reference import Receiver

    before = capture.ReceiverCapture(Receiver(1e6, 56), 4, BytesIO())
    after = capture.ReceiverCapture(Receiver(2e6, 28), 12, BytesIO())
    uninterrupted = capture.ReceiverCapture(Receiver(-1e6, 56), 6, BytesIO())
    config = Mock(return_value=after.receiver)
    change = capture.Retune(0, 1, after, config)
    records = (
        (0, 56, 4, 20, 0, 3),
        (1, 56, 6, 90, 100, 11),
        (0, 56, 4, 21, 7168, 101),
        (0, 28, 12, 22, 8000, 25),
        (1, 56, 6, 91, 7268, 12),
        (0, 28, 12, 23, 11584, 26),
        (1, 56, 6, 92, 14436, 13),
    )
    packets = [
        pack_narrowband(NarrowbandHeader(rx, 0, decim, epoch, sequence, tick, 0),
                        wire, [(code, -code)] * 128)
        for wire, (rx, decim, epoch, sequence, tick, code) in enumerate(records)
    ]
    transport = Transport(packets)
    capture.collect(transport, {0: before, 1: uninterrupted}, 2, 1, retune=change)
    config.assert_called_once_with()
    assert before.blocks == 1 and after.blocks == 2 and uninterrupted.blocks == 3
    assert after.first_tick == 8000 and uninterrupted.last.tick == 14436
    assert uninterrupted.gaps == []
    assert after.stream.getvalue() == IQ.pack(25, -25) * 128 + IQ.pack(26, -26) * 128
    assert not transport.active


def test_joint_capture_selects_persistent_track_that_fits_rx():
    from io import BytesIO

    centre, clock, tag = 451e6, 56e6, 7
    rx = capture.ReceiverCapture(capture.Receiver(0, 112), 13, BytesIO())
    tune = Mock(side_effect=lambda receiver: receiver)
    selection = capture.TrackSelection(capture.SignalDetector(centre, clock), centre, rx, tune)
    radio = Mock(channel=0)
    radio.status.return_value = {"tag": tag, "enabled": True, "fault": False}
    spectrum = capture.SpectrumCapture(radio, tag, 5)
    packets = [pack_narrowband(NarrowbandHeader(0, 0, 112, 13, 0, 1024, 0), 0,
                               [(9, -9)] * 128)]

    for frame in range(5):
        flags = 1 if frame == 1 else 0
        header = ReportHeader(0, frame, frame * BINS, tag, 0, flags, 0)
        power = np.ones(BINS, dtype=np.uint32)
        power[480:486] = 100
        power[528:530] = 20
        powers = np.fft.ifftshift(power).tolist()
        packets.extend(pack_report(header, len(packets), powers, powers))
        if frame == 3:
            packets.append(pack_narrowband(
                NarrowbandHeader(0, 0, 112, 13, 0, 4096, 0), len(packets), [(7, -7)] * 128,
            ))
    transport = Transport(packets)
    capture.collect(transport, {0: rx}, 1, 1, spectrum=spectrum, selection=selection)
    [request] = tune.call_args.args
    assert request.offset_hz == pytest.approx(16.5 * clock / BINS)
    assert selection.selected["frame_tick"] == 3 * BINS
    assert selection.selected["requested_centre_hz"] == centre + request.offset_hz
    assert rx.stream.getvalue() == IQ.pack(7, -7) * 128
    assert len(spectrum.reports) == 5
    assert [call.args[0] for call in radio.enable.call_args_list] == [True, False]


def test_joint_capture_exits_when_no_track_fits_rx():
    from io import BytesIO

    rx = capture.ReceiverCapture(capture.Receiver(0, 112), 13, BytesIO())
    tune = Mock()
    selection = capture.TrackSelection(capture.SignalDetector(451e6, 56e6), 451e6, rx, tune)
    radio = Mock(channel=0)
    radio.status.return_value = {"tag": 7, "enabled": True, "fault": False}
    spectrum = capture.SpectrumCapture(radio, 7, 2)
    packets = []
    for frame in range(2):
        header = ReportHeader(0, frame, frame * BINS, 7, 0, 0, 0)
        packets.extend(pack_report(header, len(packets), [1] * BINS, [1] * BINS))
    transport = Transport(packets)
    with pytest.raises(RuntimeError, match="No stable S1 track"):
        capture.collect(transport, {0: rx}, 1, 1, spectrum=spectrum, selection=selection)
    tune.assert_not_called()
    assert not transport.active and not transport.packets
