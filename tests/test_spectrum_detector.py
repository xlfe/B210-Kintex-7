from dataclasses import asdict
from pathlib import Path
import struct
import tarfile
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from spectrum_detector import SignalDetector, replay
from spectrum_transport import BINS, SpectrumReassembly

LO, RATE = 100e6, 56e6
BIN_HZ = RATE / 1024
FRAME_TICKS = 32 * 1024


def report(shifted_power, seq, tick, *, flags=0, tag=1, dropped=0):
    return {
        "tag": tag, "channel": 0, "sequence": seq, "tick": tick, "flags": flags,
        "average_log2": 5, "dropped": dropped,
        "mean_power": np.fft.ifftshift(shifted_power).tolist(),
    }


def test_detection_and_false_alarm_targets_at_stated_snr():
    rng = np.random.default_rng(28650)
    hits = false_alarms = 0
    detector = SignalDetector(LO, RATE)
    for frame in range(2000):
        power = rng.gamma(shape=32, scale=1 / 32, size=1024)
        present = frame % 2 == 1
        if present:
            power[601:604] += 10 ** (8 / 10)
        # Alternate labelled epochs to measure acquisition separately from hysteresis.
        signals = detector.push(report(power, frame, frame * FRAME_TICKS, tag=frame))
        if present:
            hits += any(signal.low_bin <= 602 < signal.high_bin for signal in signals)
        else:
            false_alarms += bool(signals)
    print(f"S1 synthetic +8 dB: {hits}/1000 detected, {false_alarms}/1000 false-positive frames")
    assert hits / 1000 >= 0.95
    assert false_alarms / 1000 <= 0.01


def test_burst_hysteresis_estimates_frequency_and_resets_after_gaps():
    high = np.ones(1024)
    high[531:534] = 8
    low = np.ones(1024)
    low[531:534] = 2.5
    tick = 2**64 - FRAME_TICKS
    start, = SignalDetector(LO, RATE).push(report(high, 0, 0))
    assert start.centre_hz == LO + 20 * BIN_HZ
    assert start.bandwidth_hz == 3 * BIN_HZ
    data = [
        report(high, 2**32 - 1, tick),
        report(low, 0, 0),
        report(high, 1, FRAME_TICKS, flags=2),
        report(low, 2, FRAME_TICKS * 2),
        report(high, 4, FRAME_TICKS * 4, dropped=1),
    ]
    frames = replay({"centre_frequency_hz": LO, "sample_rate_hz": RATE, "reports": data})["frames"]
    assert frames[1]["signals"][0]["first_tick"] == tick
    assert frames[1]["signals"][0]["track"] == frames[0]["signals"][0]["track"]
    assert not frames[2]["signals"] and not frames[3]["signals"]
    assert frames[4]["signals"][0]["track"] != frames[0]["signals"][0]["track"]


def test_bad_power_and_report_width_are_rejected():
    detector = SignalDetector(LO, RATE)
    values = np.ones(1024)
    values[900] = np.nan
    with pytest.raises(ValueError, match="finite nonnegative"):
        detector.push(report(values, 0, 0))
    values = np.ones(1024)
    item = report(values, 1, FRAME_TICKS)
    item["average_log2"] = 17
    with pytest.raises(ValueError, match="averaging"):
        detector.push(item)


def test_archived_gpif_reports_with_adc_flags_are_excluded():
    archive = Path(__file__).resolve().parents[1] / "reports/evidence/c2a-vivado-2026.2.tar.gz"
    if archive.stat().st_size < 1024:
        pytest.skip("The inherited C2a evidence Git LFS object is unavailable")
    parser = SpectrumReassembly()
    detector = SignalDetector(LO, RATE)
    observed = []
    packet = bytearray()
    with tarfile.open(archive) as bundle:
        for line in bundle.extractfile("audit/report-gpif/output.txt"):
            word, last = line.split()
            value = int(word, 16)
            packet.extend(struct.pack("<II", value >> 32, value & 0xffffffff))
            if last != b"1":
                continue
            if struct.unpack_from("<I", packet, 4)[0] == 0xc0:
                item = parser.push(packet)
                if item is not None:
                    header, powers, _ = item
                    observed.append(header.sequence)
                    assert header.flags == 2
                    assert detector.push({**asdict(header), "mean_power": powers}) == []
            packet.clear()
    assert observed == [0, 2]


def test_live_cli_emits_each_detection_before_receiving_the_next_report(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    import b210_spectrum
    from spectrum_transport import ReportHeader, pack_report
    from test_b210_spectrum_cli import Registers, Transport

    image = tmp_path / "image.bin"
    image.write_bytes(b"image")
    output = tmp_path / "live.jsonl"
    device = Mock()
    device.get_master_clock_rate.return_value = RATE
    device.set_rx_freq.return_value = SimpleNamespace(actual_rf_freq=LO, actual_dsp_freq=0)
    device.get_rx_freq.return_value = LO
    device.get_rx_gain.return_value = 20
    device.get_rx_bandwidth.return_value = 40e6
    device.get_clock_source.return_value = "internal"
    device.get_rx_antenna.return_value = "RX2"

    class ImageRegisters(Registers):
        def peek64(self, offset):
            identity = {8: 0x4232314B0001000F, 16: 0xC001, 24: 1}
            return identity[offset] if offset in identity else super().peek64(offset)

    registers = ImageRegisters()
    device.get_user_settings_iface.return_value = registers
    uhd = SimpleNamespace(
        usrp=SimpleNamespace(MultiUSRP=Mock(return_value=device)),
        types=SimpleNamespace(TuneRequest=float), __version__="simulated",
    )
    monkeypatch.setitem(sys.modules, "uhd", uhd)
    shifted = np.ones(1024, dtype=int)
    shifted[531:534] = 8
    powers = np.fft.ifftshift(shifted).tolist()
    packets = [
        packet
        for sequence, flags in ((0, 0), (1, 2))
        for packet in pack_report(ReportHeader(0, sequence, sequence * FRAME_TICKS, 7, 5, flags, 0),
                                  sequence * 8, powers, powers)
    ]

    class LiveTransport(Transport):
        def read_packet(self, *, pump_idle):
            if len(self.packets) == 8:
                events = [json.loads(line) for line in output.read_text().splitlines()]
                assert [event["type"] for event in events] == ["capture", "frame"]
                assert events[1]["signals"][0]["centre_hz"] == LO + 20 * BIN_HZ
            return super().read_packet(pump_idle=pump_idle)

    transport = LiveTransport(packets)
    monkeypatch.setattr(b210_spectrum, "DiagnosticStream", lambda _: transport)
    monkeypatch.setattr(sys, "argv", [
        "b210_spectrum.py", str(output), "--detect-live", "--fpga", str(image),
        "--serial", "test-radio", "--expect-build-id", "0000000000000001",
        "--frequency", str(LO), "--gain", "20", "--count", "2", "--tag", "7",
    ])
    b210_spectrum.main()
    events = [json.loads(line) for line in output.read_text().splitlines()]
    assert [event["type"] for event in events] == ["capture", "frame", "frame", "complete"]
    assert events[2]["flags"] == 2 and not events[2]["signals"]
    assert events[-1]["report_count"] == 2 and "reports" not in events[-1]
    assert not transport.active


def test_off_bin_bursts_from_windowed_iq():
    # At +8 dB per nearest bin, require >=95% detections and <=1% false frames.
    rng = np.random.default_rng(8342)
    samples = np.arange(BINS)
    window = 0.54 - 0.46 * np.cos(2 * np.pi * samples / BINS)
    noise_power = np.sum(window**2)
    half_bin_gain = abs(np.sum(window * np.exp(1j * np.pi * samples / BINS)))
    amplitude = np.sqrt(noise_power * 10**0.8) / half_bin_gain
    detector = SignalDetector(LO, RATE)
    hits = false_frames = 0
    trials = 128
    for trial in range(trials):
        bin_offset = int(rng.integers(-380, 381)) + 0.5
        carrier = amplitude * np.exp(2j * np.pi * bin_offset * samples / BINS)
        truth = LO + bin_offset * BIN_HZ
        for present in (False, True):
            noise = (rng.normal(size=(32, BINS)) + 1j * rng.normal(size=(32, BINS))) / np.sqrt(2)
            iq = noise + present * carrier
            power = np.mean(abs(np.fft.fft(iq * window, axis=-1))**2, axis=0)
            sequence = 2 * trial + int(present)
            signals = detector.push(report(np.fft.fftshift(power), sequence,
                                           sequence * FRAME_TICKS, tag=sequence))
            if present:
                hits += any(abs(signal.centre_hz - truth) <= BIN_HZ / 2 for signal in signals)
            else:
                false_frames += bool(signals)
    print(f"S1 windowed IQ: {hits}/{trials} detected, {false_frames}/{trials} false-positive frames")
    assert hits / trials >= 0.95
    assert false_frames / trials <= 0.01
