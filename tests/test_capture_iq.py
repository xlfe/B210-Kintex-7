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


def test_capture_sidecar_runs_through_dc_comparison(tmp_path, monkeypatch):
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
    for name, amplitude in (("baseline", 0.25), ("candidate", 0.125)):
        image = tmp_path / f"{name}.bin"
        image.write_text(name)
        output = tmp_path / name
        monkeypatch.setattr(sys, "argv", [
            "capture_iq.py", str(output), "--fpga", str(image), "--serial", "test-serial",
            "--stimulus-id", "test-tone", "--samples", "1024", "--rate", "56000000",
            "--frequency", "100000000", "--lo-offset", "1000000", "--gain", "20",
            "--bandwidth", "56000000", "--dc-tracking", "off",
        ])
        main()
        uhd.usrp.MultiUSRP.assert_called_with(f"type=b200,serial=test-serial,fpga={image}")
        paths.extend([output / "capture.iq", output / "capture.json"])

    types.TuneRequest.assert_called_with(100e6, 1e6)
    radio.set_rx_dc_offset.assert_called_with(enb=False, chan=0)
    result = compare_dc(paths, 0)
    assert result["magnitude_reduction_percent"] == 50
    assert result["baseline_metadata"]["actual_rf_frequency_hz"] == 101e6
    assert result["baseline_metadata"]["fpga_sha256"] != result["candidate_metadata"]["fpga_sha256"]
