import json
import subprocess
import sys

import numpy as np
import pytest

from test_b210_adsb import SCRIPTS, frame
from b210_route_detections import route
from spectrum_detector import replay
from spectrum_transport import BINS


def test_s1_replay_routes_only_matching_rf_and_time(tmp_path):
    rate = 8_000_000
    lo = 1089_500_000
    message = "8D40621D58C382D690C8AC2863A7"
    bits = np.unpackbits(np.frombuffer(bytes.fromhex(message), dtype=np.uint8))
    iq = np.r_[np.zeros(180), frame(bits, 4), np.zeros(4096)]
    n = np.arange(iq.size)
    iq *= np.exp(2j * np.pi * 500000 / rate * n)
    iq += 0.12 * np.exp(-2j * np.pi * 2500000 / rate * n)
    source = tmp_path / "capture.iq"
    iq.astype("<c8").tofile(source)
    metadata = {
        "origin": "synthetic", "generator": "shifted Mode S", "seed": None,
        "channels": 1, "sample_count": iq.size, "sample_rate_hz": rate,
        "centre_frequency_hz": lo, "format": "cf32", "iq_order": "IQ",
        "byte_order": "little", "full_scale": 1, "discontinuities": [],
    }
    anchor = 2**64 - 64
    reports = []
    for sequence in range(4):
        power = np.ones(BINS)
        if sequence in (0, 3):
            power[BINS // 2 + 60:BINS // 2 + 69] = 30
        if sequence == 0:
            power[BINS // 2 - 322:BINS // 2 - 317] = 20
        reports.append({
            "tick": (anchor + sequence * BINS) % 2**64,
            "tag": 1, "channel": 0, "sequence": sequence,
            "average_log2": 0, "dropped": 0, "flags": 0,
            "mean_power": np.fft.ifftshift(power).tolist(),
        })
    detections = replay({"sample_rate_hz": rate, "centre_frequency_hz": lo, "reports": reports})
    detection_path = tmp_path / "s1.json"
    detection_path.write_text(json.dumps(detections))
    sidecar = tmp_path / "capture.json"
    sidecar.write_text(json.dumps(metadata))
    output = tmp_path / "labels.json"
    subprocess.run([
        sys.executable, str(SCRIPTS / "b210_route_detections.py"), str(detection_path),
        str(source), str(sidecar), str(output), "--anchor-tick", str(anchor),
        "--anchor-sample", "0",
    ], check=True)
    result = json.loads(output.read_text())
    first, second, later = result["tracks"]
    assert first["classification"] == later["classification"] == "unknown"
    assert not first["mode_s_rf_match"]
    assert later["mode_s_rf_match"]
    assert second["classification"] == "mode-s-extended-squitter"
    assert second["evidence"] == [{
        "first_input_sample_index": 180, "frame_hex": message, "downlink_format": 17,
    }]
    assert len(result["inputs"]) == 3
    with pytest.raises(ValueError, match="contiguous"):
        route(detections, source, {**metadata, "discontinuities": [50]}, 0, anchor, 0)


def test_narrowband_sync_routing_with_distinct_tick_rate(tmp_path):
    rate, clock, period = 500_000, 56_000_000, 500_000 / 4800
    centre, offset, lead = 451_000_000, 2100, 19
    rng = np.random.default_rng(712)
    word = "755FD7DF75F7"
    binary = f"{int(word, 16):048b}"
    sync = [int(binary[i:i + 2], 2) for i in range(0, 48, 2)]
    dibits = np.r_[rng.integers(0, 4, 36), sync, rng.integers(0, 4, 48)]
    edges = lead + np.arange(len(dibits) + 1) * period
    inst = 648 * np.array([1, 3, -1, -3])[dibits] + offset
    phase = np.r_[0.0, np.cumsum(inst) * period]
    times = np.arange(int(np.ceil(edges[-1])))
    signal = np.exp(2j * np.pi * np.interp(times, edges, phase) / rate)
    capture = tmp_path / "capture.iq"
    signal.astype("<c8").tofile(capture)
    metadata = {
        "origin": "synthetic", "generator": "C2c DMR sync", "seed": 712,
        "channels": 1, "sample_count": signal.size, "sample_rate_hz": rate,
        "centre_frequency_hz": centre, "format": "cf32", "iq_order": "IQ",
        "byte_order": "little", "full_scale": 1, "discontinuities": [],
    }
    anchor = 2**64 - 200_000
    sync_tick = int((lead + 36 * period + 1) * clock / rate)
    reports = []
    for sequence, first in enumerate((sync_tick - 500, sync_tick + 9000)):
        power = np.ones(BINS)
        power[BINS // 2 - 1:BINS // 2 + 2] = 25
        if sequence == 0:
            power[BINS // 2 + 3:BINS // 2 + 6] = 30
        reports.append({
            "tick": (anchor + first) % 2**64, "tag": 1, "channel": 0,
            "sequence": sequence, "average_log2": 0, "dropped": 0, "flags": 0,
            "mean_power": np.fft.ifftshift(power).tolist(),
        })
    detections = replay({"sample_rate_hz": clock, "centre_frequency_hz": centre, "reports": reports})
    found, off_channel, later = route(detections, capture, metadata, 0, anchor, 0,
                                      fsk_sync=True, max_carrier_offset=3500)
    assert found["classification"] == "dmr"
    [event] = found["evidence"]
    assert event["sync_hex"] == word
    assert event["carrier_offset_hz"] == pytest.approx(offset, abs=40)
    assert off_channel["classification"] == later["classification"] == "unknown"
    assert not off_channel["fsk_rf_match"]
    assert later["fsk_rf_match"]

    # Model two S1 tracks that both cover the recovered carrier and tick.
    frame_at_sync = detections["frames"][0]
    overlapping = next(item for item in frame_at_sync["signals"] if item["track"] == found["track"])
    frame_at_sync["signals"].append({**overlapping, "track": later["track"] + 1})
    routed = route(detections, capture, metadata, 0, anchor, 0,
                   fsk_sync=True, max_carrier_offset=3500)
    ambiguous = [item for item in routed if item["ambiguous_hits"]]
    assert [item["track"] for item in ambiguous] == [found["track"], later["track"] + 1]
    for item in ambiguous:
        assert item["ambiguous_hits"] == 1
        assert item["classification"] == "unknown"
        assert not item["evidence"]
