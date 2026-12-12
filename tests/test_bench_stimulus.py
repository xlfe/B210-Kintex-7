import json
from hashlib import sha256
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from bench_stimulus import prepare, prepare_vector, stimulus_blocks, transmit
from bench_mode_vectors import write_vector


@pytest.mark.parametrize(("kind", "offsets"), [
    ("tone", [10_000]), ("sweep", [-10_000, 10_000]),
    ("multitone", [-10_000, 10_000]), ("burst", [10_000]),
])
def test_stimuli(kind, offsets):
    spec = {
        "kind": kind, "sample_count": 65_560, "sample_rate_hz": 100_000,
        "amplitude_fs": 0.5, "offsets_hz": offsets,
        "burst_start_sample": 65_530, "burst_sample_count": 20,
    }
    values = np.concatenate(list(stimulus_blocks(spec)))
    assert len(values) == spec["sample_count"]
    assert np.abs(values).max() <= 0.5 + np.finfo(np.float32).eps
    if kind == "burst":
        assert np.flatnonzero(values).tolist() == list(range(65_530, 65_550))
    elif kind == "tone":
        assert np.angle(values[65_536] / values[65_535]) == pytest.approx(np.pi / 5)
    elif kind == "sweep":
        steps = np.angle(values[1:] / values[:-1])
        assert steps[0] == pytest.approx(-np.pi / 5, abs=1e-5)
        assert steps[-1] == pytest.approx(np.pi / 5, abs=1e-4)
    else:
        assert abs(values.imag).max() < 1e-7
        assert values[0] == 0.5


@pytest.mark.parametrize("use_fixture", [False, True])
def test_only_armed_bench_run_sends_iq_and_writes_sidecar(tmp_path, monkeypatch, use_fixture):
    spec = tmp_path / "tone.json"
    spec.write_text(json.dumps({
        "kind": "tone", "sample_count": 17, "sample_rate_hz": 100_000,
        "amplitude_fs": 0.25, "offsets_hz": [10_000],
    }))
    stimulus = tmp_path / "stimulus"
    if use_fixture:
        vector = tmp_path / "vector"
        write_vector(vector, "4fsk", 42)
        prepare_vector(vector, stimulus, 768_000, 0.25)
    else:
        prepare(spec, stimulus)
    metadata = json.loads((stimulus / "stimulus.json").read_text())
    expected = np.fromfile(stimulus / "stimulus.iq", dtype="<c8")
    calls = []
    sent_samples = []

    def send(values, metadata, timeout):
        calls.append((values.shape[1], metadata.start_of_burst,
                      metadata.has_time_spec, metadata.end_of_burst))
        accepted = min(8, values.shape[1])
        sent_samples.extend(values[0, :accepted])
        return accepted

    radio = Mock()
    radio.get_tx_rate.return_value = metadata["sample_rate_hz"]
    radio.get_tx_freq.return_value = 1e9
    radio.get_tx_gain.return_value = 0
    radio.get_clock_source.return_value = "external"
    radio.get_time_source.return_value = "external"
    radio.get_time_now.return_value.get_real_secs.return_value = 5
    radio.get_tx_stream.return_value.send.side_effect = send
    fake = SimpleNamespace(__version__="test", usrp=SimpleNamespace(
        MultiUSRP=Mock(return_value=radio), StreamArgs=Mock(),
    ), types=SimpleNamespace(
        TuneRequest=Mock(), TimeSpec=Mock(),
        TXMetadata=lambda: SimpleNamespace(start_of_burst=False, end_of_burst=False, has_time_spec=False),
    ))
    monkeypatch.setitem(sys.modules, "uhd", fake)
    image = tmp_path / "fpga.bin"
    image.write_bytes(b"simulated image")
    firmware = tmp_path / "fx3.hex"
    firmware.write_bytes(b"firmware fixture")
    args = SimpleNamespace(stimulus=stimulus, output=tmp_path / "result", arm=False,
                           fpga=image, fx3=firmware, serial="test-B", frequency=1e9, gain=0, channel=0,
                           clock="external", time_source="external", start_time=6)
    with pytest.raises(SystemExit, match="disarmed"):
        transmit(args)
    fake.usrp.MultiUSRP.assert_not_called()
    assert not args.output.exists()
    args.arm = True
    transmit(args)
    fake.usrp.MultiUSRP.assert_called_once_with(f"type=b200,serial=test-B,fpga={image},fw={firmware}")
    assert calls[0][1:] == (True, True, False)
    assert all(call[1:] == (False, False, False) for call in calls[1:-1])
    assert calls[-1] == (0, False, False, True)
    np.testing.assert_array_equal(sent_samples, expected)
    if use_fixture:
        fixture = json.loads((vector / "capture.json").read_text())
        assert metadata["sample_count"] == fixture["sample_count"] * 16
        assert metadata["source_fixture"]["sha256"] == fixture["iq_sha256"]
        assert metadata["truth"]["sample_index_scale"] == 16
        assert max(abs(expected)) == pytest.approx(0.25)
    result = json.loads((args.output / "transmit.json").read_text())
    assert result["host_samples_accepted"] == expected.size
    assert result["device_serial"] == "test-B"
    assert result["fx3_requested_sha256"] == sha256(firmware.read_bytes()).hexdigest()
    assert result["device_start_seconds"] == 6


def test_prepare_vector_rejects_edited_iq(tmp_path):
    vector = tmp_path / "vector"
    write_vector(vector, "4fsk", 42)
    with (vector / "capture.iq").open("ab") as source:
        source.write(b"tampered")
    output = tmp_path / "stimulus"
    with pytest.raises(ValueError, match="does not match"):
        prepare_vector(vector, output, 768_000, 0.25)
    assert not output.exists()
