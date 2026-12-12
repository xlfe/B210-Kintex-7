#!/usr/bin/env python3
"""Benchmark host capture of eight C2c streams from prebuilt packets."""

import argparse
from contextlib import nullcontext
from hashlib import sha256
from io import BytesIO
import json
import platform
import statistics
import time

from b210_narrowband_capture import ReceiverCapture, collect
from narrowband_reference import DECIMATIONS, RADIO_RATE, Receiver
from narrowband_transport import IQ, NarrowbandHeader, SAMPLES_PER_PACKET, pack_narrowband


CHANNELS = 8


class Replay:
    def __init__(self, packets):
        self.packets = iter(packets)

    def leased(self):
        return nullcontext()

    def renew(self):
        pass

    def read_packet(self, *, pump_idle):
        return next(self.packets)


def benchmark(decimation, blocks, repeats):
    tick_stride = SAMPLES_PER_PACKET * decimation
    # Include distinct values for each sample as well as each receiver.
    pattern = [
        [((rx + 1) * (i + 1), -((rx + 2) * (i + 1))) for i in range(SAMPLES_PER_PACKET)]
        for rx in range(CHANNELS)
    ]
    packets = [
        pack_narrowband(NarrowbandHeader(rx, 0, decimation, rx, n, n * tick_stride, 0),
                        n * CHANNELS + rx, pattern[rx])
        for n in range(blocks) for rx in range(CHANNELS)
    ]
    expected = [
        sha256(b"".join(IQ.pack(*sample) for sample in samples) * blocks).hexdigest()
        for samples in pattern
    ]
    payload = CHANNELS * blocks * SAMPLES_PER_PACKET * IQ.size
    runs = []
    for _ in range(repeats):
        transport = Replay(packets)
        captures = {
            rx: ReceiverCapture(Receiver(0, decimation), rx, BytesIO())
            for rx in range(CHANNELS)
        }
        cpu_start = time.process_time()
        start = time.perf_counter()
        collect(transport, captures, blocks, 120)
        elapsed = time.perf_counter() - start
        cpu = time.process_time() - cpu_start
        for rx, capture in captures.items():
            if capture.blocks != blocks or capture.gaps or capture.duplicates:
                raise RuntimeError(f"Replay did not preserve receiver {rx} continuity")
            if sha256(capture.stream.getbuffer()).hexdigest() != expected[rx]:
                raise RuntimeError(f"Replay IQ differs on receiver {rx}")
        runs.append({
            "wall_seconds": elapsed, "cpu_seconds": cpu,
            "payload_bytes_per_second": payload / elapsed,
            "packets_per_second": len(packets) / elapsed,
        })
    return {
        "machine": platform.machine(), "python": platform.python_version(),
        "receiver_count": CHANNELS, "blocks_per_receiver": blocks,
        "sample_rate_per_receiver_hz": RADIO_RATE / decimation,
        "nominal_aggregate_payload_bytes_per_second": CHANNELS * RADIO_RATE / decimation * IQ.size,
        "payload_bytes_per_run": payload, "output_iq_sha256_by_receiver": expected,
        "median_payload_bytes_per_second": statistics.median(r["payload_bytes_per_second"] for r in runs),
        "runs": runs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decimation", type=int, choices=DECIMATIONS, default=28)
    parser.add_argument("--blocks", type=int, default=4096)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if min(args.blocks, args.repeats) < 1:
        parser.error("Blocks and repeats must be positive")
    print(json.dumps(benchmark(args.decimation, args.blocks, args.repeats), indent=2))


if __name__ == "__main__":
    main()
