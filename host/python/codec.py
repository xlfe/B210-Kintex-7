"""Simulation reference codec for time-aligned mixed-rate SC16 packets."""
from dataclasses import dataclass
from struct import Struct

from window_budget import FRAME_LIMIT, WINDOW_TICKS, part_lengths

WRAPPER = Struct("<IIII")
HEADER = Struct("<I4sQIIHHBBH")
DESCRIPTOR = Struct("<IIQIHBB")
MAGIC = b"C2MX"
VERSION = 1
MASK32 = (1 << 32) - 1


@dataclass(frozen=True)
class Lane:
    lane: int
    sequence: int
    epoch: int
    tick: int
    dropped: int
    iq: bytes
    flags: int = 0


@dataclass(frozen=True)
class Part:
    sequence: int
    tick: int
    cohort: int
    present: int
    index: int
    count: int
    lanes: tuple[Lane, ...]


def encode(sid, sequence, tick, cohort, lanes):
    lanes = sorted(lanes, key=lambda lane: lane.lane)
    if not 0 < cohort <= MASK32 or len({lane.lane for lane in lanes}) != len(lanes):
        raise ValueError("Invalid cohort or repeated lane")
    groups = []
    remaining = lanes
    for size in part_lengths([len(lane.iq) // 4 for lane in lanes]):
        capacity = size - WRAPPER.size - HEADER.size
        group = []
        for lane in remaining:
            if not 0 <= lane.lane < 32 or not cohort & (1 << lane.lane):
                raise ValueError("Lane outside cohort")
            if not tick <= lane.tick < tick + WINDOW_TICKS or not lane.iq or len(lane.iq) % 4:
                raise ValueError("Invalid lane timestamp or IQ length")
            length = DESCRIPTOR.size + len(lane.iq)
            if length > capacity:
                break
            group.append(lane)
            capacity -= length
        groups.append((size, group))
        remaining = remaining[len(group):]
    if remaining:
        raise ValueError("Invalid lane payload")
    frames = []
    for index, (size, group) in enumerate(groups):
        packet_sequence = (sequence + index) & MASK32
        present = sum(1 << lane.lane for lane in group)
        first = min(lane.tick for lane in group)
        data = WRAPPER.pack(0x20000000 | (packet_sequence & 4095) << 16 | size,
                            sid, first >> 32, first & MASK32)
        data += HEADER.pack(packet_sequence, MAGIC, tick, cohort, present,
                            index, len(groups), VERSION, 0, 0)
        for lane in group:
            data += DESCRIPTOR.pack(lane.sequence, lane.epoch, lane.tick,
                                    lane.dropped, len(lane.iq) // 4, lane.lane, lane.flags)
        data += b"".join(lane.iq for lane in group)
        frames.append(data.ljust(size, b"\0"))
    return frames


def decode(sid, frame):
    offset = WRAPPER.size + HEADER.size
    if not offset <= len(frame) <= FRAME_LIMIT or len(frame) % 8:
        raise ValueError("Invalid frame length")
    word, actual_sid, first_high, first_low = WRAPPER.unpack_from(frame)
    sequence, magic, tick, cohort, present, index, count, version, fmt, reserved = HEADER.unpack_from(frame, WRAPPER.size)
    if (word != (0x20000000 | (sequence & 4095) << 16 | len(frame))
            or sid != actual_sid or magic != MAGIC or version != VERSION or fmt or reserved
            or not present or present & ~cohort or not index < count <= cohort.bit_count()):
        raise ValueError("Invalid mixed-rate frame header")
    lanes = [lane for lane in range(32) if present & (1 << lane)]
    payload = offset + len(lanes) * DESCRIPTOR.size
    if payload > len(frame):
        raise ValueError("Truncated descriptors")
    result = []
    for lane in lanes:
        seq, epoch, first, dropped, samples, actual_lane, flags = DESCRIPTOR.unpack_from(frame, offset)
        end = payload + 4 * samples
        if actual_lane != lane or not samples or end > len(frame) or not tick <= first < tick + WINDOW_TICKS:
            raise ValueError("Invalid mixed-rate lane descriptor")
        result.append(Lane(lane, seq, epoch, first, dropped, frame[payload:end], flags))
        offset += DESCRIPTOR.size
        payload = end
    if (min(lane.tick for lane in result) != (first_high << 32 | first_low)
            or len(frame) - payload != -payload % 8 or any(frame[payload:])):
        raise ValueError("Invalid CHDR timestamp or padding")
    return Part(sequence, tick, cohort, present, index, count, tuple(result))
