"""Record independent C2c receiver streams as SC16 IQ files."""

import argparse
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from functools import partial
import math
from pathlib import Path
import secrets
import time
from typing import BinaryIO, Callable
from uuid import uuid4

import numpy as np

from b210_c0_probe import DiagnosticStream
from b210_extension import read_identity
from b210_narrowband_control import configure_receiver
from b210_spectrum import SpectrumRadio
from narrowband_reference import DECIMATIONS, PHASE_MODULUS, Receiver
from narrowband_transport import IQ, RADIO_RATE, SAMPLES_PER_PACKET, NarrowbandHeader, unpack_narrowband_payload
from offline_measure import fingerprint, save_json
from spectrum_transport import SpectrumReassembly
from spectrum_detector import SignalDetector


@dataclass
class ReceiverCapture:
    receiver: Receiver
    epoch: int
    stream: BinaryIO
    blocks: int = 0
    duplicates: int = 0
    first_tick: int | None = None
    last: NarrowbandHeader | None = None
    gaps: list = field(default_factory=list)

    def accept(self, header, payload):
        if header.decimation != self.receiver.decimation:
            raise ValueError("Decimation changed within the requested receiver epoch")
        if self.last is None:
            self.first_tick = header.tick
        else:
            advance = (header.sequence - self.last.sequence) % 2**32
            if advance == 0:
                if header != self.last:
                    raise ValueError("Inconsistent duplicate narrowband header")
                self.duplicates += 1
                return
            if advance >= 2**31:
                raise ValueError("Out-of-order narrowband block")
            expected = (self.last.tick + self.receiver.decimation * SAMPLES_PER_PACKET) % 2**64
            if advance != 1 or header.tick != expected or header.dropped_samples != self.last.dropped_samples:
                self.gaps.append({
                    "sample_index": self.blocks * SAMPLES_PER_PACKET,
                    "expected_tick": expected, "actual_tick": header.tick,
                    "missing_blocks": advance - 1, "dropped_samples": header.dropped_samples,
                })
        self.stream.write(payload)
        self.blocks += 1
        self.last = header


@dataclass
class Retune:
    receiver: int
    after: int
    capture: ReceiverCapture
    apply: Callable[[], Receiver]

    def finished(self, originals, blocks):
        if self.capture.blocks < blocks:
            return False
        first = self.capture.first_tick
        return all(
            number == self.receiver or (
                original.blocks >= blocks and (original.last.tick - first) % 2**64 < 2**63
            )
            for number, original in originals.items()
        )


class StockCapture:
    """Pump the UHD stock streamer without using the idle diagnostic reader."""

    def __init__(self, stream, types, sink, sample_rate):
        self.stream = stream
        self.types = types
        self.sink = sink
        self.sample_rate = sample_rate
        self.expected_tick = None
        self.first_tick = None
        self.metadata = types.RXMetadata()
        self.buffer = np.empty((1, min(256, stream.get_max_num_samps())), dtype=np.complex64)
        self.samples = 0
        self.overflows = []
        self.timeouts = 0
        self.discontinuities = []
        self.gap = False

    def start(self):
        command = self.types.StreamCMD(self.types.StreamMode.start_cont)
        command.stream_now = True
        self.stream.issue_stream_cmd(command)

    def stop(self):
        self.stream.issue_stream_cmd(self.types.StreamCMD(self.types.StreamMode.stop_cont))

    def receive(self, *, record=True):
        count = self.stream.recv(self.buffer, self.metadata, 0.01)
        if not record:
            return
        code = self.metadata.error_code
        errors = self.types.RXMetadataErrorCode
        if code == errors.timeout:
            self.timeouts += 1
            return
        if code == errors.overflow:
            self.overflows.append({"sample_index": self.samples})
            self.gap = True
            return
        if code != errors.none:
            raise RuntimeError(f"Stock UHD RX failed: {self.metadata.strerror()}")
        if count:
            if self.metadata.has_time_spec:
                tick = self.metadata.time_spec.to_ticks(self.sample_rate)
                if self.first_tick is None:
                    self.first_tick = tick
                self.gap |= self.expected_tick is not None and tick != self.expected_tick
                self.expected_tick = tick + count
            else:
                self.expected_tick = None
            if self.gap and self.samples:
                self.discontinuities.append(self.samples)
            self.gap = False
            self.sink.write(self.buffer[0, :count].astype("<c8", copy=False).tobytes())
            self.samples += count


@dataclass
class SpectrumCapture:
    radio: SpectrumRadio
    tag: int
    count: int
    reports: list = field(default_factory=list)
    reassembly: SpectrumReassembly = field(default_factory=SpectrumReassembly)
    status: dict | None = None

    @property
    def complete(self):
        return len(self.reports) == self.count

    def accept(self, packet):
        if self.complete:
            return
        assembled = self.reassembly.push(packet)
        if assembled is None:
            return
        header, mean, peak = assembled
        if header.tag != self.tag or header.channel != self.radio.channel:
            return
        report = {**asdict(header), "mean_power": mean, "peak_power": peak}
        self.reports.append(report)
        if self.complete:
            status = self.radio.status()
            if not status["enabled"] or status["tag"] != self.tag or status["fault"]:
                raise RuntimeError("Spectrum mode, tune tag or scheduling state changed")
            self.radio.enable(False)
            self.status = status
        return report

    def stop_if_needed(self):
        if self.status is None:
            self.radio.enable(False)


@dataclass
class TrackSelection:
    detector: SignalDetector
    centre_hz: float
    capture: ReceiverCapture
    tune: Callable[[Receiver], Receiver]
    counts: dict = field(default_factory=dict)
    selected: dict | None = None

    def consider(self, report):
        if self.selected is not None:
            return
        signals = self.detector.push(report)
        self.counts = {item.track: self.counts.get(item.track, 0) + 1 for item in signals}
        decimation = self.capture.receiver.decimation
        usable_width = 0.36 * self.capture.receiver.output_rate
        for item in sorted(signals, key=lambda signal: (-signal.peak_snr_db, signal.track)):
            if self.counts[item.track] < 2 or item.bandwidth_hz > usable_width:
                continue
            # Tune to the midpoint of the detected bins so both edges
            # fit inside the receiver's modelled passband.
            midpoint = (item.low_bin + item.high_bin - 1) / 2
            offset = self.detector.offsets[0] + self.detector.bin_hz * midpoint
            if abs(offset) + self.capture.receiver.output_rate / 2 >= RADIO_RATE / 2:
                continue
            requested = Receiver(offset, decimation)
            self.capture.receiver = self.tune(requested)
            self.selected = {
                **asdict(item), "requested_centre_hz": self.centre_hz + offset,
                "actual_centre_hz": self.centre_hz + self.capture.receiver.actual_offset_hz,
            }
            return


def collect(transport, captures, blocks, timeout, *, stock=None, retune=None, spectrum=None, selection=None):
    """Collect a bounded number of complete blocks from each requested epoch."""
    with transport.leased(), ExitStack() as stack:
        if spectrum is not None:
            spectrum.radio.configure(spectrum.tag)
            stack.callback(spectrum.stop_if_needed)
            spectrum.radio.enable(True)
        deadline = time.monotonic() + timeout
        renew_at = time.monotonic() + 0.2
        active = captures.copy() if selection is None else {}
        complete = set()
        since_stock = 0
        def finished():
            iq_complete = retune.finished(captures, blocks) if retune else len(complete) == len(captures)
            return iq_complete and (spectrum is None or spectrum.complete)

        while not finished():
            now = time.monotonic()
            if now >= deadline:
                message = f"Completed {len(complete)} of {len(captures)} narrowband receivers"
                if spectrum is not None:
                    message += f" and {len(spectrum.reports)} of {spectrum.count} spectrum reports"
                raise TimeoutError(message)
            if now >= renew_at:
                transport.renew()
                renew_at = now + 0.2
            packet = transport.read_packet(pump_idle=stock is None)
            if stock is not None and (not packet or since_stock == 64):
                stock.receive()
                since_stock = 0
            if not packet:
                if stock is None:
                    time.sleep(0.001)
                continue
            since_stock += 1
            decoded = unpack_narrowband_payload(packet)
            if decoded is None:
                if spectrum is not None:
                    report = spectrum.accept(packet)
                    if report is not None and selection is not None and selection.selected is None:
                        selection.consider(report)
                        if selection.selected is not None:
                            active[0] = selection.capture
                        elif spectrum.complete:
                            raise RuntimeError("No stable S1 track fit the requested C2c passband")
                continue
            _, header, payload = decoded
            capture = active.get(header.receiver)
            if header.radio != 0 or capture is None or header.epoch != capture.epoch or header.receiver in complete:
                continue
            capture.accept(header, payload)
            if retune and header.receiver == retune.receiver and capture is captures[header.receiver]:
                if capture.blocks == retune.after:
                    retune.capture.receiver = retune.apply()
                    active[header.receiver] = retune.capture
            elif capture.blocks == blocks and (retune is None or header.receiver == retune.receiver):
                complete.add(header.receiver)


def drain_after_stop(transport, *, stock=None):
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        if not transport.read_packet(pump_idle=stock is None):
            if not transport.status()["fpga_packet_pending"]:
                return
            if stock is not None:
                stock.receive(record=False)
    raise TimeoutError("C0 extension did not drain after stop")


def receiver_argument(value):
    try:
        number, offset, decimation = value.split(":")
        number = int(number)
        if not 0 <= number < 8:
            raise ValueError("receiver must be zero through seven")
        return number, Receiver(float(offset), int(decimation))
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"Expected RECEIVER:OFFSET_HZ:DECIMATION ({error})") from error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--fpga", required=True, type=Path)
    parser.add_argument("--expect-build-id", required=True)
    parser.add_argument("--frequency", type=float, required=True)
    parser.add_argument("--gain", type=float, required=True)
    parser.add_argument("--bandwidth", type=float, default=56e6)
    parser.add_argument("--clock", default="internal")
    parser.add_argument("--antenna", default="RX2")
    channels = parser.add_mutually_exclusive_group(required=True)
    channels.add_argument("--receiver", type=receiver_argument, action="append")
    channels.add_argument("--select-decimation", type=int, choices=DECIMATIONS,
                          help="tune receiver 0 to a persistent S1 track")
    parser.add_argument("--blocks", type=int, default=32, help="complete 128-sample blocks per receiver")
    parser.add_argument("--retune", type=receiver_argument, help="retune one selected receiver during capture")
    parser.add_argument("--retune-after", type=int, help="initial blocks to record on the receiver being retuned")
    parser.add_argument("--stock-rate", type=float, help="also capture stock RX on radio 0 at this sample rate")
    parser.add_argument("--spectrum-reports", type=int, default=0,
                        help="also capture this many tagged C2a reports on radio 0")
    parser.add_argument("--timeout", type=float, default=10)
    args = parser.parse_args()
    expected = args.expect_build_id.lower()
    if len(expected) != 16 or any(char not in "0123456789abcdef" for char in expected):
        parser.error("Supply a 16-digit FPGA build ID")
    automatic = args.select_decimation is not None
    if automatic and args.spectrum_reports < 2:
        parser.error("Automatic selection requires at least two --spectrum-reports")
    requested = args.receiver or [(0, Receiver(0, args.select_decimation))]
    receivers = dict(requested)
    if (len(receivers) != len(requested) or not 70e6 <= args.frequency <= 6e9
            or not all(math.isfinite(value) for value in (args.gain, args.bandwidth, args.timeout))
            or min(args.bandwidth, args.timeout, args.blocks) <= 0 or args.spectrum_reports < 0
            or (args.stock_rate is not None and not 0 < args.stock_rate <= RADIO_RATE)):
        parser.error("Invalid receiver selection, RF settings, capture length or timeout")
    if automatic and args.retune is not None:
        parser.error("Manual retuning requires an explicitly selected receiver")
    if (args.retune is None) != (args.retune_after is None) or (
            args.retune is not None and (args.retune[0] not in receivers or args.retune_after < 1)):
        parser.error("Supply a selected --retune receiver with a positive --retune-after count")
    if args.output.exists() or not args.fpga.is_file() or "," in str(args.fpga.resolve()) + args.serial:
        parser.error("Supply an unused output path and an existing FPGA path without commas")

    import uhd

    image = fingerprint(args.fpga.resolve())
    device = uhd.usrp.MultiUSRP(
        f"type=b200,serial={args.serial},fpga={image['path']},master_clock_rate={RADIO_RATE},enable_user_regs"
    )
    registers = device.get_user_settings_iface(0)
    identity = read_identity(registers)
    if identity["build_id"] != expected:
        raise SystemExit("Running image ID does not match the requested ID")
    device.set_clock_source(args.clock)
    device.set_rx_rate(args.stock_rate if args.stock_rate is not None else RADIO_RATE, 0)
    rate = device.get_master_clock_rate()
    if abs(rate - RADIO_RATE) > 1:
        raise SystemExit("UHD did not select the 56 MHz radio clock")
    tune = device.set_rx_freq(uhd.types.TuneRequest(args.frequency), 0)
    device.set_rx_agc(False, 0)
    device.set_rx_gain(args.gain, 0)
    device.set_rx_bandwidth(args.bandwidth, 0)
    device.set_rx_antenna(args.antenna, 0)
    transport = DiagnosticStream(device)
    metadata = {
        "format": "sc16", "byte_order": "little", "iq_order": "IQ", "channels": 1,
        "full_scale": 2048, "origin": "hardware", "device_channel": 0, "device_serial": args.serial,
        "actual_rf_frequency_hz": tune.actual_rf_freq,
        "gain_db": device.get_rx_gain(0), "analogue_bandwidth_hz": device.get_rx_bandwidth(0),
        "clock_source": device.get_clock_source(), "antenna": device.get_rx_antenna(0),
        "fpga_sha256": image["sha256"], "fpga_build_id": expected, "uhd_version": uhd.__version__,
        "master_clock_rate_hz": rate,
    }

    spectrum = None
    if args.spectrum_reports:
        spectrum = SpectrumCapture(SpectrumRadio(registers, identity, 0), secrets.randbits(32),
                                   args.spectrum_reports)
        metadata["joint_capture_id"] = uuid4().hex
        metadata["tick_domain"] = "radio-0-vita-time"

    args.output.mkdir()
    captures = {}
    recordings = {}
    starting_epoch = secrets.randbits(32)
    with ExitStack() as stack:
        selection = None
        for number, request in receivers.items():
            epoch = (starting_epoch + number) % 2**32
            stack.callback(configure_receiver, registers, identity, number, 0, request.decimation, epoch, enable=False)
            receiver = request if automatic else configure_receiver(
                registers, identity, number, request.offset_hz, request.decimation, epoch)
            stream = stack.enter_context((args.output / f"receiver-{number}.iq").open("xb"))
            captures[number] = ReceiverCapture(receiver, epoch, stream)
            recordings[f"receiver-{number}"] = (number, captures[number])
        if automatic:
            selected_capture = captures[0]

            def tune_track(request):
                return configure_receiver(registers, identity, 0, request.offset_hz,
                                          request.decimation, selected_capture.epoch)

            selection = TrackSelection(SignalDetector(tune.actual_rf_freq, rate),
                                       tune.actual_rf_freq, selected_capture, tune_track)
        retune = None
        if args.retune is not None:
            number, request = args.retune
            epoch = (starting_epoch + 8 + number) % 2**32
            stream = stack.enter_context((args.output / f"receiver-{number}-retuned.iq").open("xb"))

            apply_retune = partial(configure_receiver, registers, identity, number,
                                   request.offset_hz, request.decimation, epoch)
            retune = Retune(number, args.retune_after, ReceiverCapture(request, epoch, stream), apply_retune)
            recordings[f"receiver-{number}-retuned"] = (number, retune.capture)
        stock = None
        if args.stock_rate is not None:
            stream_args = uhd.usrp.StreamArgs("fc32", "sc16")
            stream_args.channels = [0]
            stock = StockCapture(device.get_rx_stream(stream_args), uhd.types,
                                 stack.enter_context((args.output / "stock.iq").open("xb")), device.get_rx_rate(0))
            stock.start()
            stack.callback(stock.stop)
        start_wall, start_cpu = time.monotonic(), time.process_time()
        try:
            collect(transport, captures, args.blocks, args.timeout, stock=stock, retune=retune, spectrum=spectrum,
                    selection=selection)
        finally:
            wall, cpu = time.monotonic() - start_wall, time.process_time() - start_cpu
            samples = sum(captured.blocks for _, captured in recordings.values()) * SAMPLES_PER_PACKET
            save_json(args.output / "run.json", {
                "requested_blocks_per_receiver": args.blocks,
                "blocks_by_receiver": {str(number): captured.blocks for number, captured in captures.items()},
                "retuned_receiver": retune.receiver if retune else None,
                "retuned_blocks": retune.capture.blocks if retune else 0,
                "retune_after": retune.after if retune else None,
                "sample_payload_bytes": samples * IQ.size,
                "receive_wall_seconds": wall,
                "receive_cpu_seconds": cpu,
                "payload_bytes_per_second": samples * IQ.size / wall if wall else None,
                "stock_samples": stock.samples if stock is not None else None,
                "stock_overflows": len(stock.overflows) if stock is not None else None,
                "selected_track": selection.selected if selection is not None else None,
            })
            if spectrum is not None:
                save_json(args.output / "spectrum.json", {
                    **metadata, "sample_rate_hz": rate, "centre_frequency_hz": tune.actual_rf_freq,
                    "tag": spectrum.tag, "reports": spectrum.reports,
                    "report_count": len(spectrum.reports), "complete": spectrum.status is not None,
                    "radio_status": spectrum.status,
                    "incomplete_reports": spectrum.reassembly.incomplete_reports,
                })
            if stock is not None and stock.samples:
                save_json(args.output / "stock.json", {
                    **{key: value for key, value in metadata.items() if key != "tick_domain"},
                    "format": "cf32", "full_scale": 1.0,
                    "sample_count": stock.samples, "sample_rate_hz": stock.sample_rate,
                    "first_sample_tick": stock.first_tick,
                    "centre_frequency_hz": device.get_rx_freq(0),
                    "discontinuities": stock.discontinuities, "overflow_events": stock.overflows,
                    "timeout_events": stock.timeouts,
                })
            for name, (number, captured) in recordings.items():
                if captured.last is None:
                    continue
                offset = captured.receiver.phase_step * rate / PHASE_MODULUS
                required = (retune.after if retune and number == retune.receiver
                            and captured is captures[number] else args.blocks)
                save_json(args.output / f"{name}.json", {
                    **metadata, "receiver": number, "epoch": captured.epoch,
                    "sample_rate_hz": rate / captured.receiver.decimation,
                    "sample_count": captured.blocks * SAMPLES_PER_PACKET,
                    "complete": captured.blocks >= required, "first_radio_tick": captured.first_tick,
                    "centre_frequency_hz": tune.actual_rf_freq + offset, "narrowband_offset_hz": offset,
                    "discontinuities": [gap["sample_index"] for gap in captured.gaps],
                    "overflow_events": captured.gaps, "dropped_samples": captured.last.dropped_samples,
                    "duplicate_blocks": captured.duplicates,
                })
        drain_after_stop(transport, stock=stock)


if __name__ == "__main__":
    main()
