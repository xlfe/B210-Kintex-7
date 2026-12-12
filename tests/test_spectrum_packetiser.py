from pathlib import Path
from struct import pack
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from spectrum_transport import ReportHeader, pack_report


def read_packets(path):
    observed = []
    packet = bytearray()
    for line in path.read_text().splitlines():
        value, last = line.split()
        data = int(value, 16)
        packet += pack("<II", data >> 32, data & 0xffffffff)
        if last == "1":
            observed.append(bytes(packet))
            packet.clear()
    assert not packet
    return observed


def test_packetiser_matches_host_wire_format(tmp_path):
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_spectrum_packetiser_tb", "-o", "sim",
        next((ROOT / "fpga").rglob("b210_spectrum_packetiser.v")),
        ROOT / "tests/rtl/b210_spectrum_packetiser_tb.sv",
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "sim"], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SPECTRUM_PACKETISER_PASS bins=2048 words=4192" in result.stdout
    observed = read_packets(tmp_path / "output.txt")
    expected = []
    for channel in (0, 1):
        header = ReportHeader(
            channel, 0xfffffff0 + channel, 0xf000000012345670 + channel,
            0xb2100100 + channel, 9, 1 << channel, 3 + channel,
        )
        expected.extend(pack_report(
            header, (0xfffffffc + channel * 8) % 2**32,
            [0x100000000 + i for i in range(1024)], [0x2000000000 - i for i in range(1024)],
        ))
    assert observed == expected


def test_bus_serialises_two_complete_radio_reports(tmp_path):
    fifo = next((ROOT / "fpga").rglob("b210_spectrum_packetiser.v")).parent
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_spectrum_bus_tb", "-o", "sim",
        fifo / "b210_spectrum_packetiser.v", fifo / "b210_spectrum_bus.v",
        ROOT / "tests/rtl/b210_spectrum_bus_tb.sv",
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "sim"], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SPECTRUM_BUS_PASS" in result.stdout

    expected = []
    for channel in (0, 1):
        header = ReportHeader(
            channel, 71 + 10 * channel, 100 + 100 * channel,
            500 + 100 * channel, 9, channel, channel,
        )
        mean = [index << (10 * channel) for index in range(1024)]
        expected.extend(pack_report(header, channel * 8, mean, [v + 1 for v in mean]))
    assert read_packets(tmp_path / "output.txt") == expected
