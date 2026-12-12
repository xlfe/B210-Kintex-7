"""Packet-level C0 model with a word-clocked FX3 endpoint.

The model abstracts GPIF pin timing and clock crossing. Its endpoint accepts
one 32-bit word per ready cycle, after complete-packet admission.
"""

from collections import deque
from struct import Struct

EXTENSION_SID = 0xC0
STOCK_SIDS = (0xA0, 0xB0)
HEADER = Struct("<IIIII")
TIMESTAMP_FLAG = 1 << 29


def encode_extension(sequence, timestamp, payload):
    size = HEADER.size + len(payload)
    if size % 8 or size > 0xFFF8:
        raise ValueError("extension packet must be 64-bit aligned and fit CHDR length")
    header = TIMESTAMP_FLAG | ((sequence & 0xFFF) << 16) | size
    return HEADER.pack(header, EXTENSION_SID, timestamp >> 32,
                       timestamp & 0xFFFFFFFF, sequence) + payload


def decode_extension(packet):
    if len(packet) < HEADER.size:
        raise ValueError("truncated extension header")
    header, sid, high, low, sequence = HEADER.unpack_from(packet)
    if (sid != EXTENSION_SID or header >> 28 != 2 or
            (header & 0xFFFF) != len(packet) or len(packet) % 8 or
            ((header >> 16) & 0xFFF) != (sequence & 0xFFF)):
        raise ValueError("invalid extension header")
    return sequence, (high << 32) | low, packet[HEADER.size:]


class TransportModel:
    """Model a stock-first mux feeding a bounded FX3 packet gate."""

    def __init__(self, gate_words, extension_queue_frames):
        if gate_words < (HEADER.size + 7) // 8 * 2 or extension_queue_frames < 1:
            raise ValueError("gate and extension queue must hold a frame")
        self.gate_words = gate_words
        self.extension_queue_frames = extension_queue_frames
        self.reset()

    def reset(self):
        self.cycle = 0
        self.deadline = 0
        self.sequence = 0
        self.dropped = 0
        self._stock = (deque(), deque())
        self._extension = deque()
        self._next_radio = 0
        self._inflight = b""
        self._offset = 0

    def renew(self, cycles):
        if cycles < 1:
            raise ValueError("lease must last at least one cycle")
        self.deadline = self.cycle + cycles

    def stop(self):
        self.deadline = self.cycle
        self.dropped += len(self._extension)
        self._extension.clear()

    def offer_stock(self, radio, packet):
        if not packet or len(packet) % 4 or len(packet) > 4 * self.gate_words:
            raise ValueError("stock packet cannot fit the gate")
        self._stock[radio].append(packet)

    def offer_extension(self, timestamp, payload):
        if self.cycle >= self.deadline:
            return False
        packet = encode_extension(self.sequence, timestamp, payload)
        self.sequence = (self.sequence + 1) & 0xFFFFFFFF
        if len(packet) > 4 * self.gate_words or len(self._extension) >= self.extension_queue_frames:
            self.dropped += 1
            return False
        self._extension.append(packet)
        return True

    def tick(self, ready):
        """Return an accepted word and end-of-packet flag, or None."""
        if self.cycle >= self.deadline:
            self.stop()
        self.cycle += 1
        if not self._inflight:
            for radio in (self._next_radio, 1 - self._next_radio):
                if self._stock[radio]:
                    self._inflight = self._stock[radio].popleft()
                    self._next_radio = 1 - radio
                    break
            else:
                if self._extension:
                    self._inflight = self._extension.popleft()
        if not ready or not self._inflight:
            return None
        end = self._offset + 4
        word = self._inflight[self._offset:end]
        last = end == len(self._inflight)
        self._offset = 0 if last else end
        if last:
            self._inflight = b""
        return word, last
