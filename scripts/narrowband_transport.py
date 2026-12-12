"""Frame timestamped C2c SC16 samples on the C0 extension stream."""

from dataclasses import dataclass
from struct import Struct

from b210_transport_model import decode_extension, encode_extension

MAGIC = int.from_bytes(b"C2NB", "little")
HEADER = Struct("<IIIBBBBIIHH")
IQ = Struct("<hh")
SAMPLES_PER_PACKET = 128
RADIO_RATE = 56_000_000


@dataclass(frozen=True)
class NarrowbandHeader:
    receiver: int
    radio: int
    decimation: int
    epoch: int
    sequence: int
    tick: int
    dropped_samples: int

    def __post_init__(self):
        if (not 0 <= self.receiver < 8 or self.radio not in (0, 1)
                or self.decimation not in (28, 56, 112) or not 0 <= self.tick < 2**64
                or any(not 0 <= value < 2**32 for value in
                       (self.epoch, self.sequence, self.dropped_samples))):
            raise ValueError("Invalid narrowband report metadata")


def pack_narrowband(header, wire_sequence, samples):
    if len(samples) != SAMPLES_PER_PACKET:
        raise ValueError("Expected a complete narrowband sample block")
    metadata = HEADER.pack(
        MAGIC, header.sequence, header.epoch, header.receiver, header.radio,
        header.decimation, 0, header.dropped_samples, RADIO_RATE, SAMPLES_PER_PACKET, 0,
    )
    return encode_extension(wire_sequence, header.tick, metadata + b"".join(IQ.pack(*sample) for sample in samples))


def unpack_narrowband_payload(packet):
    """Validate a C2c packet and return its little-endian SC16 payload bytes."""
    wire_sequence, tick, payload = decode_extension(packet)
    if len(payload) == 4 or payload[:4] != b"C2NB":
        return None
    if len(payload) != HEADER.size + SAMPLES_PER_PACKET * IQ.size:
        raise ValueError("Invalid narrowband packet length")
    (_, sequence, epoch, receiver, radio, decimation, flags,
     dropped, radio_rate, count, reserved) = HEADER.unpack_from(payload)
    if flags or reserved or radio_rate != RADIO_RATE or count != SAMPLES_PER_PACKET:
        raise ValueError("Invalid narrowband packet header")
    return (
        wire_sequence, NarrowbandHeader(receiver, radio, decimation, epoch, sequence, tick, dropped),
        payload[HEADER.size:],
    )


def unpack_narrowband(packet):
    """Decode a C2c packet into IQ tuples or return None for another payload."""
    unpacked = unpack_narrowband_payload(packet)
    if unpacked is None:
        return None
    wire_sequence, header, payload = unpacked
    return wire_sequence, header, tuple(IQ.iter_unpack(payload))
