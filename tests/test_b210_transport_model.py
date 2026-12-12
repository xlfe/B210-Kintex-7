from struct import pack

import pytest

from scripts.b210_transport_model import (
    STOCK_SIDS,
    TransportModel,
    decode_extension,
    encode_extension,
)


def stock_packet(radio, seq, timestamp):
    return pack("<IIQII", 0x20000018 | (seq << 16), STOCK_SIDS[radio],
                ((timestamp & 0xFFFFFFFF) << 32) | (timestamp >> 32),
                0x80007FFF, 0x1234ABCD)


def receive(model, cycles=96):
    packets, pending = [], bytearray()
    for cycle in range(cycles):
        result = model.tick(ready=cycle % 4 != 2)
        if result is not None:
            word, last = result
            pending.extend(word)
            if last:
                packets.append(bytes(pending))
                pending.clear()
    assert not pending
    return packets


def test_timestamp_sid_and_sequence_wire_format():
    packet = encode_extension(0x123456, 0xFEDCBA9801234567, b"test")
    assert packet.hex() == "18005624c000000098badcfe674523015634120074657374"
    assert decode_extension(packet) == (0x123456, 0xFEDCBA9801234567, b"test")
    with pytest.raises(ValueError):
        decode_extension(packet[:-4])


def test_two_stock_radios_keep_payload_timestamps_and_arbitration():
    packets = [stock_packet(radio, seq, 0x1234567800000000 + seq)
               for seq in range(3) for radio in range(2)]
    baseline = TransportModel(8, 2)
    candidate = TransportModel(8, 2)
    candidate.renew(96)
    assert candidate.offer_extension(55, b"abcd")
    for i, packet in enumerate(packets):
        baseline.offer_stock(i % 2, packet)
        candidate.offer_stock(i % 2, packet)
    assert receive(baseline) == packets
    actual = receive(candidate)
    assert actual[:-1] == packets
    assert decode_extension(actual[-1]) == (0, 55, b"abcd")


def test_stalled_inflight_frame_is_atomic_and_overflow_leaves_gap():
    model = TransportModel(8, 1)
    model.renew(100)
    assert model.offer_extension(10, b"test")
    assert model.tick(True) == (bytes.fromhex("18000020"), False)
    for _ in range(20):
        assert model.tick(False) is None
    assert model.offer_extension(11, b"test")
    assert not model.offer_extension(12, b"test")
    assert model.dropped == 1
    packet = stock_packet(1, 0, 999)
    model.offer_stock(1, packet)
    remainder = []
    for _ in range(5):
        remainder.append(model.tick(True))
    assert [last for _, last in remainder] == [False] * 4 + [True]
    assert decode_extension(bytes.fromhex("18000020") + b"".join(
        word for word, _ in remainder)) == (0, 10, b"test")
    stock, extension = receive(model, cycles=24)
    assert stock == packet
    assert decode_extension(extension) == (1, 11, b"test")
    model.renew(100)
    assert model.offer_extension(13, b"test")
    assert decode_extension(receive(model)[0]) == (3, 13, b"test")


def test_expiry_purges_pending_frames_but_allows_started_frame_to_drain():
    model = TransportModel(8, 2)
    assert not model.offer_extension(0, b"test")
    model.renew(1)
    assert model.offer_extension(10, b"test")
    assert model.offer_extension(11, b"test")
    assert model.tick(False) is None
    assert decode_extension(receive(model)[0]) == (0, 10, b"test")
    assert not model.offer_extension(12, b"test")
    assert model.dropped == 1
    model.reset()
    assert receive(model) == []
    assert model.dropped == 0
