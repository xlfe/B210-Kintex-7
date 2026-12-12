from collections import deque
from contextlib import contextmanager
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from b210_spectrum import CONTROL_OFFSET, TAG_OFFSET, SpectrumRadio, collect_reports
from spectrum_transport import ReportHeader, pack_report


class Registers:
    def __init__(self):
        self.words = {TAG_OFFSET: 0, CONTROL_OFFSET: 0}
        self.commands = []

    def poke32(self, offset, value):
        self.commands.append((offset, value))
        self.words[offset] = value

    def peek64(self, offset):
        if offset == TAG_OFFSET:
            return self.words[TAG_OFFSET] << 32 | self.words[CONTROL_OFFSET] * 3
        return 0


class Transport:
    def __init__(self, packets):
        self.packets = deque(packets)
        self.active = False

    @contextmanager
    def leased(self):
        self.active = True
        try:
            yield
        finally:
            self.active = False

    def read_packet(self, *, pump_idle):
        assert pump_idle
        return self.packets.popleft() if self.packets else None

    def status(self):
        return {"fpga_packet_pending": bool(self.packets)}


def test_capture_ignores_other_channel_and_stale_epochs_and_stops():
    registers = Registers()
    radio = SpectrumRadio(registers, {"capabilities": "4001"}, channel=0)
    packets = []
    for sequence, (channel, tag) in enumerate(((1, 30), (0, 20), (0, 30))):
        packets.extend(pack_report(ReportHeader(channel, sequence, 42, tag, 9, 0, 0),
                                   sequence * 8, [1] * 1024, [2] * 1024))
    transport = Transport(packets)
    collected = collect_reports(transport, radio, 30, 1, 1)
    assert registers.commands == [(CONTROL_OFFSET, 0), (TAG_OFFSET, 30),
                                  (CONTROL_OFFSET, 1), (CONTROL_OFFSET, 0)]
    assert not transport.active
    assert len(collected["reports"]) == 1
    report = collected["reports"][0]
    assert (report["sequence"], report["tag"], report["tick"]) == (2, 30, 42)
    assert report["mean_power"] == (1,) * 1024
    assert report["peak_power"] == (2,) * 1024
