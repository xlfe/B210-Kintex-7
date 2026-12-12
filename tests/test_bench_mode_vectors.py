import hashlib
import json

import numpy as np
import pytest
from scipy.io.wavfile import read

from test_b210_adsb import SCRIPTS
from b210_adsb import decode as adsb, extended_squitters
from b210_dpsk import decode as dpsk
from b210_fm import convert
from b210_fsk import decode as fsk
from bench_mode_vectors import MODES, write_vector
from bench_stimulus import prepare_vector


@pytest.mark.parametrize("mode", MODES)
def test_fixture_replay(tmp_path, mode):
    vector = tmp_path / "vector"
    other = tmp_path / "repeat"
    write_vector(vector, mode, 42)
    write_vector(other, mode, 42)
    iq = vector / "capture.iq"
    metadata = json.loads((vector / "capture.json").read_text())
    assert metadata == json.loads((other / "capture.json").read_text())
    assert iq.read_bytes() == (other / "capture.iq").read_bytes()
    assert hashlib.sha256(iq.read_bytes()).hexdigest() == metadata["iq_sha256"]
    truth = metadata["truth"]
    if mode == "fm":
        output = tmp_path / "audio"
        convert(iq, metadata, output, 0, 48000, 5000, 81)
        rate, pcm = read(output / "fm-0000.wav")
        time = (np.arange(pcm.size) * 2 + 1) / metadata["sample_rate_hz"]
        expected = truth["peak_deviation_hz"] / 5000 * np.sin(2 * np.pi * truth["tone_hz"] * time)
        assert rate == 48000
        np.testing.assert_allclose(pcm[20:-20] / 32768, expected[20:-20], atol=0.001)
    elif mode == "mode-s":
        [result] = extended_squitters(adsb(iq, metadata, 0, 81, 2))
        assert result["frame_hex"] == truth["frame_hex"]
        assert result["first_input_sample_index"] == truth["first_preamble_sample_index"]
    else:
        if mode == "4fsk":
            [result] = fsk(iq, metadata, 0, truth["symbol_rate"], truth["tones_hz"], 81)
        else:
            [result] = dpsk(iq, metadata, 0, truth["symbol_rate"], mode, 0, 81)
        assert result["first_input_sample_index"] == truth["first_symbol_sample_index"]
        assert result["symbol_indices"] == truth["symbol_indices"]


def test_cli_writes_vector(tmp_path):
    import subprocess
    import sys

    output = tmp_path / "vector"
    subprocess.run([sys.executable, str(SCRIPTS / "bench_mode_vectors.py"),
                    "4fsk", str(output), "--seed", "23"], check=True)
    assert json.loads((output / "capture.json").read_text())["seed"] == 23


def test_playback_4fsk_survives_decoder_wav_conversion(tmp_path):
    vector = tmp_path / "vector"
    playback = tmp_path / "playback"
    audio = tmp_path / "audio"
    write_vector(vector, "4fsk", 42)
    prepare_vector(vector, playback, 768_000, 0.25)
    metadata = json.loads((playback / "stimulus.json").read_text())
    full_scale_hz = 10000
    convert(playback / "stimulus.iq", metadata, audio, 0, 48000, full_scale_hz, 811)
    manifest = json.loads((audio / "manifest.json").read_text())
    [span] = manifest["spans"]
    rate, pcm = read(audio / span["file"])

    truth = metadata["truth"]
    period = rate // truth["symbol_rate"]
    first = truth["first_symbol_sample_index"] + period // 2
    labels = truth["symbol_indices"]
    expected_tones = np.asarray(truth["tones_hz"])
    centres = first + period * np.arange(len(labels))
    assert span["first_input_sample_index"] == 1
    assert span["clipped_audio_samples"] == 0
    measured_hz = pcm[centres] * (full_scale_hz / 32768)
    recovered = np.argmin(abs(measured_hz[:, None] - expected_tones), axis=1)
    np.testing.assert_array_equal(recovered, labels)
