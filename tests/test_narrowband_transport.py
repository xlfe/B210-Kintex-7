from pathlib import Path
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from b210_transport_model import encode_extension
from narrowband_transport import NarrowbandHeader, pack_narrowband, unpack_narrowband
from spectrum_transport import ReportHeader, SpectrumReassembly, pack_report


def test_packetiser_matches_host_encoder_under_stalls(tmp_path):
    fifo = next((ROOT / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib/fifo"))
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_narrowband_packetiser_tb", "-o", tmp_path / "packet",
        ROOT / "tests/rtl/b210_narrowband_packetiser_tb.sv", fifo / "b210_narrowband_packetiser.v",
    ], check=True)
    sim = subprocess.run(["vvp", tmp_path / "packet"], capture_output=True, text=True, check=True)
    beats = [line.split()[1:] for line in sim.stdout.splitlines() if line.startswith("C2NB ")]
    assert [last for _, last in beats] == ["0"] * 69 + ["1"]
    packet = b"".join(struct.pack("<II", int(word[:8], 16), int(word[8:], 16)) for word, _ in beats)
    header = NarrowbandHeader(7, 1, 112, 0x12345678, 0xFFFFFFFE, 0xFFFFFFFFFFFFFF50, 256)
    samples = tuple((i, 99 - i) for i in range(-64, 64))
    assert len(packet) == 560
    assert packet == pack_narrowband(header, 0xFFFFFFFF, samples)
    assert unpack_narrowband(packet) == (0xFFFFFFFF, header, samples)


def test_decoder_ignores_other_extension_types_and_rejects_corrupt_header():
    assert unpack_narrowband(encode_extension(0, 0, b"C2NB")) is None
    spectrum = next(pack_report(ReportHeader(0, 0, 0, 1, 0, 0, 0), 0, [0] * 1024, [0] * 1024))
    assert unpack_narrowband(spectrum) is None
    header = NarrowbandHeader(0, 0, 28, 1, 0, 0, 0)
    packet = bytearray(pack_narrowband(header, 0, [(0, 0)] * 128))
    packet[35] = 1
    with pytest.raises(ValueError, match="header"):
        unpack_narrowband(packet)


def test_narrowband_packets_do_not_break_an_interleaved_spectrum_report():
    spectrum_header = ReportHeader(0, 2, 100, 1, 0, 0, 0)
    spectrum_packets = pack_report(spectrum_header, 0, [1] * 1024, [2] * 1024)
    narrow = NarrowbandHeader(0, 0, 28, 1, 0, 10, 0)
    narrow_packet = pack_narrowband(narrow, 12, [(1, 2)] * 128)
    reader = SpectrumReassembly()
    result = None
    for packet in spectrum_packets:
        result = reader.push(packet)
        assert reader.push(narrow_packet) is None
    assert result == (spectrum_header, (1,) * 1024, (2,) * 1024)
    assert reader.incomplete_reports == 0


def test_bus_arbitrates_complete_blocks_and_keeps_stock_priority(tmp_path):
    fifo = next((ROOT / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib/fifo"))
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_narrowband_bus_tb", "-o", tmp_path / "bus",
        ROOT / "tests/rtl/b210_narrowband_bus_tb.sv",
        *(fifo / name for name in ("b210_narrowband_packetiser.v", "b210_narrowband_bus.v",
                                   "b210_rx_extension_mux.v")),
    ], check=True)
    sim = subprocess.run(["vvp", tmp_path / "bus"], capture_output=True, text=True, check=True)
    assert "C2NB_BUS_PASS" in sim.stdout
    packets = []
    packet = bytearray()
    for line in sim.stdout.splitlines():
        if line.startswith("WIRE "):
            _, word, last = line.split()
            packet.extend(struct.pack("<II", int(word[:8], 16), int(word[8:], 16)))
            if last == "1":
                packets.append(bytes(packet))
                packet.clear()
    expected = []
    for sequence, (receiver, epoch) in enumerate(((0, 1), (1, 1), (2, 3), (7, 3))):
        header = NarrowbandHeader(receiver, 0, 28, epoch, epoch - 1,
                                  epoch * 100000 + receiver * 10000, 0)
        base = epoch * 1000 + receiver * 100
        expected.append(pack_narrowband(header, sequence, [(i, -i) for i in range(base, base + 128)]))
    expected.insert(1, struct.pack("<II", 8, 0xA0))
    assert not packet
    assert packets == expected
