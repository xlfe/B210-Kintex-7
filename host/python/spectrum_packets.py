"""Capability spectrum packets and ordered per-channel report assembly."""

from dataclasses import dataclass
from struct import Struct

from codec import MASK32, WRAPPER
from window_budget import FRAME_LIMIT

MAGIC = b"C2DB"
VERSION = 1
HEADER = Struct("<4sIIIIIIiiHHHHBBBB")
HEADER_BYTES = WRAPPER.size + HEADER.size


def bin_payload(bits, peak):
    if bits not in (8, 16):
        raise ValueError("Invalid spectrum code width")
    return Struct("<" + ("b" if bits == 8 else "h") * (1 + peak))


def report_lengths(bins, bits, peak):
    payload = bin_payload(bits, peak)
    capacity = (FRAME_LIMIT - HEADER_BYTES) // payload.size
    for first in range(0, bins, capacity):
        size = HEADER_BYTES + min(capacity, bins - first) * payload.size
        yield (size + 7) & ~7


@dataclass(frozen=True)
class Metadata:
    tick: int
    report: int
    epoch: int
    requested_period: int
    effective_period: int
    dropped: int
    mean_offset: int
    peak_offset: int
    averages: int
    channel: int
    fft: int
    zoom: int
    hann: bool
    bits: int
    peak: bool
    clipped: bool

    def __post_init__(self):
        if (not 0 <= self.tick < 2**64 or self.channel not in (0, 1)
                or not 0 <= self.fft <= 3 or not 0 <= self.zoom <= 3
                or not 0 < self.averages < 2**16 or self.bits not in (8, 16)
                or not 0 < self.requested_period <= MASK32
                or any(not 0 <= value <= MASK32 for value in (
                    self.report, self.epoch, self.effective_period, self.dropped))
                or any(not -2**25 <= offset < 2**25 for offset in (
                    self.mean_offset, self.peak_offset))):
            raise ValueError("Invalid spectrum report metadata")

    @property
    def bins(self):
        return 512 << self.fft

    @property
    def flags(self):
        return self.hann | ((self.bits == 16) << 1) | (self.peak << 2) | (self.clipped << 3)


@dataclass(frozen=True)
class Chunk:
    packet: int
    metadata: Metadata
    first: int
    bins: tuple[tuple[int, ...], ...]


def encode(sid, sequence, metadata, bins):
    if len(bins) != metadata.bins:
        raise ValueError("Incorrect spectrum bin count")
    payload = bin_payload(metadata.bits, metadata.peak)
    capacity = (FRAME_LIMIT - HEADER_BYTES) // payload.size
    for chunk, first in enumerate(range(0, metadata.bins, capacity)):
        number = (sequence + chunk) & MASK32
        data = bins[first:first + capacity]
        length = (HEADER_BYTES + len(data) * payload.size + 7) & ~7
        tag = 0x20000000 | (number & 4095) << 16 | length
        header = WRAPPER.pack(tag, sid, metadata.tick >> 32, metadata.tick & MASK32)
        header += HEADER.pack(MAGIC, number, metadata.report, metadata.epoch,
                              metadata.requested_period, metadata.effective_period,
                              metadata.dropped, metadata.mean_offset, metadata.peak_offset,
                              first, len(data), metadata.averages, metadata.flags,
                              metadata.channel, metadata.fft, metadata.zoom, VERSION)
        yield (header + b"".join(payload.pack(*codes) for codes in data)).ljust(length, b"\0")


def decode(sid, frame):
    if not HEADER_BYTES <= len(frame) <= FRAME_LIMIT or len(frame) % 8:
        raise ValueError("Invalid spectrum frame length")
    word, actual_sid, high, low = WRAPPER.unpack_from(frame)
    (magic, packet, report, epoch, requested, effective, dropped, mean_offset, peak_offset,
     first, count, averages, flags, channel, fft, zoom, version) = HEADER.unpack_from(frame, WRAPPER.size)
    if (magic != MAGIC or version != VERSION or flags & ~15 or sid != actual_sid
            or word != (0x20000000 | (packet & 4095) << 16 | len(frame))):
        raise ValueError("Invalid spectrum frame header")
    metadata = Metadata(high << 32 | low, report, epoch, requested, effective,
                        dropped, mean_offset, peak_offset, averages, channel, fft,
                        zoom, bool(flags & 1), 16 if flags & 2 else 8,
                        bool(flags & 4), bool(flags & 8))
    payload = bin_payload(metadata.bits, metadata.peak)
    capacity = (FRAME_LIMIT - HEADER_BYTES) // payload.size
    end = HEADER_BYTES + count * payload.size
    if (first >= metadata.bins or first % capacity or count != min(capacity, metadata.bins - first)
            or len(frame) - end != -end % 8 or any(frame[end:])):
        raise ValueError("Invalid spectrum bin range or padding")
    return Chunk(packet, metadata, first, tuple(payload.iter_unpack(frame[HEADER_BYTES:end])))


class Reassembly:
    """Return complete, metadata-consistent reports in natural FFT order."""

    def __init__(self):
        self.pending = {}
        self.incomplete = 0

    def push(self, chunk):
        meta = chunk.metadata
        channel = meta.channel
        if chunk.first == 0:
            if channel in self.pending:
                self.incomplete += 1
            self.pending[channel] = (meta, [], chunk.packet)
        if channel not in self.pending:
            return None
        expected, bins, packet = self.pending[channel]
        if meta != expected or chunk.first != len(bins) or chunk.packet != packet:
            self.incomplete += 1
            del self.pending[channel]
            return None
        bins.extend(chunk.bins)
        if len(bins) == meta.bins:
            del self.pending[channel]
            return meta, tuple(bins)
        self.pending[channel] = (meta, bins, (packet + 1) & MASK32)
        return None

    def finish(self):
        """Account for partial reports left at the end of a capture."""
        self.incomplete += len(self.pending)
        self.pending.clear()
