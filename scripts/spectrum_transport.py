"""Encode and assemble C2a reports on the leased C0 extension SID."""

from dataclasses import dataclass
from struct import Struct

from b210_transport_model import decode_extension, encode_extension

MAGIC = int.from_bytes(b"C2SP", "little")
HEADER = Struct("<IIIBBHHHII")
BIN = Struct("<QQ")
BINS = 1024
BINS_PER_PACKET = 128


@dataclass(frozen=True)
class ReportHeader:
    channel: int
    sequence: int
    tick: int
    tag: int
    average_log2: int
    flags: int
    dropped: int

    def __post_init__(self):
        unsigned_fields = (self.sequence, self.tag, self.dropped)
        if (self.channel not in (0, 1) or not 0 <= self.average_log2 <= 16
                or not 0 <= self.flags <= 3 or not 0 <= self.tick < 2**64
                or any(not 0 <= value < 2**32 for value in unsigned_fields)):
            raise ValueError("Invalid spectrum report metadata")


def pack_report(header, first_packet_sequence, mean, peak):
    """Yield the eight CHDR packets for a full report."""
    if len(mean) != BINS or len(peak) != BINS:
        raise ValueError("Incorrect spectrum report bin count")
    for first_bin in range(0, BINS, BINS_PER_PACKET):
        packet_number = (first_packet_sequence + first_bin // BINS_PER_PACKET) % 2**32
        payload = HEADER.pack(
            MAGIC, header.sequence, header.tag, header.channel, header.average_log2,
            header.flags, first_bin, BINS_PER_PACKET, header.dropped, 0,
        )
        payload += b"".join(
            BIN.pack(m, p) for m, p in zip(mean[first_bin:first_bin+BINS_PER_PACKET],
                                          peak[first_bin:first_bin+BINS_PER_PACKET], strict=True)
        )
        yield encode_extension(packet_number, header.tick, payload)


def unpack_packet(packet):
    """Return one validated spectrum payload, or None for a C0 probe."""
    packet_number, tick, payload = decode_extension(packet)
    if len(payload) == 4 or payload[:4] == b"C2NB":
        return None
    if len(payload) != HEADER.size + BINS_PER_PACKET * BIN.size:
        raise ValueError("Incorrect spectrum packet length")
    (magic, report_number, tag, channel, average_log2, flags,
     first_bin, count, dropped, reserved) = HEADER.unpack_from(payload)
    if (magic != MAGIC or reserved != 0 or count != BINS_PER_PACKET
            or first_bin % BINS_PER_PACKET or first_bin >= BINS):
        raise ValueError("Invalid spectrum packet header")
    header = ReportHeader(channel, report_number, tick, tag, average_log2, flags, dropped)
    bins = tuple(BIN.iter_unpack(payload[HEADER.size:]))
    if any(mean > peak or peak >= 2**38 for mean, peak in bins):
        raise ValueError("Invalid spectrum mean or peak bin")
    return packet_number, header, first_bin, bins


class SpectrumReassembly:
    """Assemble ordered parts per radio. Incomplete reports stay out of results."""

    def __init__(self):
        self.pending = {}
        self.incomplete_reports = 0

    def push(self, packet):
        decoded = unpack_packet(packet)
        if decoded is None:
            return None
        _, header, first_bin, bins = decoded
        channel = header.channel
        if first_bin == 0:
            if channel in self.pending:
                self.incomplete_reports += 1
            self.pending[channel] = (header, [])
        current = self.pending.get(channel)
        if current is None:
            return None
        expected, previous = current
        if header != expected or first_bin != len(previous):
            self.incomplete_reports += 1
            del self.pending[channel]
            return None
        previous.extend(bins)
        if len(previous) != BINS:
            return None
        del self.pending[channel]
        mean, peak = zip(*previous, strict=True)
        return header, mean, peak
