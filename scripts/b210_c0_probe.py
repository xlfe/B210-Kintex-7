"""Exercise the leased C0 diagnostic stream on extension-aware UHD."""

import argparse
from contextlib import contextmanager
import json
import math
import secrets
import time

if __package__:
    from .b210_transport_model import decode_extension
else:
    from b210_transport_model import decode_extension


class DiagnosticStream:
    """Use the property tree of the same UHD device that owns stock RX."""

    def __init__(self, usrp):
        tree = usrp.get_tree()
        prefix = "/mboards/0/kintex_c0/"
        if not tree.exists(prefix + "status"):
            raise ValueError("C0 requires the diagnostic FPGA image and patched UHD")
        self._status = tree.access_uint64(prefix + "status")
        self._lease = tree.access_bool(prefix + "lease")
        self._event = tree.access_uint32(prefix + "event")
        self._packet = tree.access_byte_vector(prefix + "packet")
        self._packet_idle = tree.access_byte_vector(prefix + "packet_idle")

    def status(self):
        value = self._status.get()
        flags = value >> 32
        if flags & 0xFFFFFFFC != 0x43300000:
            raise RuntimeError("C0 status signature changed")
        return {
            "leased": bool(flags & 1),
            "fpga_packet_pending": bool(flags & 2),
            "fpga_dropped": value & 0xFFFFFFFF,
        }

    def renew(self):
        self._lease.set(True)

    def stop(self):
        self._lease.set(False)

    @contextmanager
    def leased(self):
        self.renew()
        try:
            yield self
        finally:
            self.stop()

    def submit(self, payload):
        if not 0 <= payload <= 0xFFFFFFFF:
            raise ValueError("diagnostic payload must fit 32 bits")
        self._event.set(payload)

    def read_packet(self, *, pump_idle=False):
        """Read a copied CHDR packet from the extension SID."""
        prop = self._packet_idle if pump_idle else self._packet
        return bytes(prop.get())

    def poll(self, *, pump_idle=False):
        """Read a diagnostic packet, pumping USB only when stock RX is idle."""
        packet = self.read_packet(pump_idle=pump_idle)
        if not packet:
            return None
        sequence, timestamp, payload = decode_extension(packet)
        if len(payload) != 4:
            raise ValueError("unexpected C0 diagnostic payload length")
        return {
            "sequence": sequence,
            "bus_ticks": timestamp,
            "payload": int.from_bytes(payload, "little"),
        }


def run_probe(stream, payload, timeout):
    if not math.isfinite(timeout) or not 0 < timeout <= 0.5:
        raise ValueError("timeout must be greater than zero and at most 0.5 seconds")
    with stream.leased():
        stream.submit(payload)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            packet = stream.poll(pump_idle=True)
            if packet is not None and packet["payload"] == payload:
                return packet
            time.sleep(0.001)
        raise TimeoutError("no matching C0 diagnostic packet")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device-args", default="", help="UHD device arguments")
    parser.add_argument("--timeout", type=float, default=0.25)
    args = parser.parse_args()

    import uhd

    usrp = uhd.usrp.MultiUSRP(args.device_args)
    stream = DiagnosticStream(usrp)
    packet = run_probe(stream, secrets.randbits(32), args.timeout)
    print(json.dumps({"packet": packet, "status_after_stop": stream.status()}))


if __name__ == "__main__":
    main()
