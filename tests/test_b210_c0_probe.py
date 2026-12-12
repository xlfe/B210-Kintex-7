from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from scripts.b210_c0_probe import DiagnosticStream, run_probe
from scripts.b210_transport_model import encode_extension


def device():
    props = {name: Mock() for name in ("status", "lease", "event", "packet", "packet_idle")}
    def accessor(path):
        return props[path.rsplit("/", 1)[-1]]

    tree = SimpleNamespace(exists=lambda path: path == "/mboards/0/kintex_c0/status",
                           access_uint64=accessor, access_uint32=accessor,
                           access_bool=accessor, access_byte_vector=accessor)
    return DiagnosticStream(SimpleNamespace(get_tree=lambda: tree)), props


def test_idle_probe_pumps_transport_and_stops():
    stream, props = device()
    props["packet_idle"].get.side_effect = [
        [],
        list(encode_extension(4, 8, b"old!")),
        list(encode_extension(5, 9, b"test")),
    ]
    token = int.from_bytes(b"test", "little")
    assert run_probe(stream, token, 0.25) == {
        "sequence": 5, "bus_ticks": 9, "payload": token,
    }
    props["event"].set.assert_called_once_with(token)
    assert props["lease"].set.call_args_list == [call(True), call(False)]
    props["packet"].get.assert_not_called()


def test_active_poll_reads_queue_without_pumping_usb():
    stream, props = device()
    props["status"].get.return_value = (0x43300003 << 32) | 14
    assert stream.status() == {"leased": True, "fpga_packet_pending": True, "fpga_dropped": 14}
    props["packet"].get.return_value = []
    assert stream.poll() is None
    props["packet_idle"].get.assert_not_called()


def test_failed_decode_releases_lease():
    stream, props = device()
    props["packet_idle"].get.return_value = [0]
    with pytest.raises(ValueError, match="truncated"):
        run_probe(stream, 0, 0.25)
    assert props["lease"].set.call_args_list == [call(True), call(False)]
