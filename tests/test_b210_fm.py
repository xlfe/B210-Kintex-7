from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pytest
from scipy.io.wavfile import read

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from b210_fm import convert, discriminator_spans


def test_discriminator_preserves_phase_across_blocks_only():
    rate = 96000
    values = np.exp(2j * np.pi * 7000 * np.arange(14) / rate)
    values[5] = 0
    values[9:] = np.exp(-2j * np.pi * 4000 * np.arange(5) / rate)
    blocks = [(0, values[:4]), (4, values[4:9]), (9, values[9:10]), (10, values[10:])]
    spans = list(discriminator_spans(blocks, [9], rate))
    assert [(start, len(hz)) for start, hz in spans] == [(1, 4), (7, 2), (10, 4)]
    np.testing.assert_allclose(spans[0][1], 7000)
    np.testing.assert_allclose(spans[1][1], 7000)
    np.testing.assert_allclose(spans[2][1], -4000)


@pytest.mark.parametrize("block_size", [1, 113, 65536])
def test_decoder_wav_and_gap_manifest(tmp_path, block_size):
    rate = 96000
    size = 1920
    deviation = 5000
    frequency = 2500 * np.sin(2 * np.pi * 1000 * np.arange(size) / rate)
    carrier_offset = {1: 0, 113: -1800, 65536: 1900}[block_size]
    phase = np.cumsum(frequency + carrier_offset) * (2 * np.pi / rate)
    values = np.exp(1j * phase)
    values[size // 2:] *= np.exp(1.9j)
    path = tmp_path / "capture.iq"
    np.column_stack((values.real, values.imag)).astype("<f4").tofile(path)
    metadata = {
        "origin": "synthetic", "generator": "FM tone", "seed": None,
        "channels": 1, "sample_count": size, "sample_rate_hz": rate,
        "format": "cf32", "iq_order": "IQ", "byte_order": "little",
        "full_scale": 1, "discontinuities": [size // 2],
    }
    metadata["iq_sha256"] = sha256(path.read_bytes()).hexdigest()
    output = tmp_path / "audio"
    convert(path, metadata, output, 0, 48000, deviation, block_size, carrier_offset=carrier_offset)
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["carrier_offset_correction_hz"] == carrier_offset
    assert manifest["capture_metadata"] == metadata
    assert manifest["input_iq"]["sha256"] == metadata["iq_sha256"]
    assert [span["first_input_sample_index"] for span in manifest["spans"]] == [1, 961]
    for span in manifest["spans"]:
        wav_path = output / span["file"]
        assert span["sha256"] == sha256(wav_path.read_bytes()).hexdigest()
        audio_rate, pcm = read(wav_path)
        assert audio_rate == 48000
        assert pcm.dtype == np.int16
        assert pcm.shape == (480,)
        assert span["clipped_audio_samples"] == 0
        expected = frequency[span["first_input_sample_index"]::2][:480] / deviation
        np.testing.assert_allclose(pcm[20:-20] / 32768, expected[20:-20], atol=0.001)

    rejected = tmp_path / "rejected"
    with pytest.raises(ValueError, match="capture SHA-256"):
        convert(path, {**metadata, "iq_sha256": "0" * 64}, rejected, 0, 48000, deviation, block_size)
    assert not rejected.exists()
