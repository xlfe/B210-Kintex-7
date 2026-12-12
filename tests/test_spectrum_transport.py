from dataclasses import replace
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from b210_transport_model import encode_extension
from spectrum_transport import ReportHeader, SpectrumReassembly, pack_report, unpack_packet

MEAN = tuple(range(1024))
PEAK = tuple(2**37 - i for i in range(1024))
HEADER = ReportHeader(channel=0, sequence=2**32 - 1, tick=2**64 - 1,
                      tag=0xb2100001, average_log2=9, flags=2, dropped=2)


def test_spectrum_frame_round_trip_and_probe_coexistence():
    other = replace(HEADER, channel=1, tick=0, flags=1, dropped=0)
    rx = SpectrumReassembly()
    results = []
    first = list(pack_report(HEADER, 2**32 - 4, MEAN, PEAK))
    second = list(pack_report(other, 10, MEAN, PEAK))
    assert all(len(packet) == 2096 for packet in first)
    assert unpack_packet(first[4])[0] == 0
    for a, b in zip(first, second, strict=True):
        assert rx.push(encode_extension(2, 9, b"test")) is None
        for packet in (a, b):
            result = rx.push(packet)
            if result is not None:
                results.append(result)
    assert results == [(HEADER, MEAN, PEAK), (other, MEAN, PEAK)]
    assert rx.incomplete_reports == 0


def test_missing_chunk_discards_report_and_next_report_recovers():
    rx = SpectrumReassembly()
    first = list(pack_report(HEADER, 0, MEAN, PEAK))
    for packet in (first[0], *first[2:]):
        assert rx.push(packet) is None
    assert rx.incomplete_reports == 1
    next_header = replace(HEADER, sequence=0, dropped=3)
    next_report = list(pack_report(next_header, 8, MEAN, PEAK))
    for packet in next_report[:-1]:
        assert rx.push(packet) is None
    assert rx.push(next_report[-1]) == (next_header, MEAN, PEAK)


def test_corrupt_report_header_and_bin_codes_are_rejected():
    packet = bytearray(next(pack_report(HEADER, 100, MEAN, PEAK)))
    packet[20] ^= 1
    with pytest.raises(ValueError, match="header"):
        unpack_packet(packet)
    packet[20] ^= 1
    packet[48:56] = (2**38).to_bytes(8, "little")
    with pytest.raises(ValueError, match="bin"):
        unpack_packet(packet)
