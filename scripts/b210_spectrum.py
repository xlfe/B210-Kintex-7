"""Collect FPGA spectrum reports through the leased UHD extension stream."""

import argparse
import json
from dataclasses import asdict
import math
from pathlib import Path
import secrets
import time

from b210_c0_probe import DiagnosticStream
from b210_extension import read_identity
from offline_measure import fingerprint, save_json
from spectrum_transport import SpectrumReassembly

SPECTRUM_CAPABILITY = 1 << 14
TAG_OFFSET = 208
CONTROL_OFFSET = 216
SAMPLE_RATE = 56_000_000


class SpectrumRadio:
    def __init__(self, registers, identity, channel):
        if not int(identity["capabilities"], 16) & SPECTRUM_CAPABILITY:
            raise ValueError("Image does not advertise spectrum reports")
        self.registers = registers
        self.channel = channel

    def configure(self, tag):
        if not 0 <= tag < 2**32:
            raise ValueError("Tune tag must be an unsigned 32-bit value")
        self.enable(False)
        self.registers.poke32(TAG_OFFSET, tag)
        if self.status()["tag"] != tag:
            raise RuntimeError("Spectrum tune tag readback disagrees")

    def status(self):
        value = self.registers.peek64(TAG_OFFSET)
        return {
            "tag": value >> 32,
            "requested": bool(value & 1),
            "enabled": bool(value & 2),
            "fault": bool(value & 4),
            "dropped": self.registers.peek64(CONTROL_OFFSET),
        }

    def enable(self, enabled):
        self.registers.poke32(CONTROL_OFFSET, int(enabled))
        status = self.status()
        if status["requested"] != enabled:
            raise RuntimeError("Spectrum enable readback disagrees")


def collect_reports(transport, radio, tag, count, timeout, *, pump_idle=True,
                    first_stable_tick=None, on_report=None, retain_reports=True):
    """Configure a fresh tag, then collect only complete reports from it."""
    if count < 1 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Positive report count and finite positive timeout required")
    radio.configure(tag)
    settling_reports = 0
    reassembly = SpectrumReassembly()
    reports = []
    received = 0
    with transport.leased():
        deadline = time.monotonic() + timeout
        renew_at = time.monotonic() + 0.2
        try:
            radio.enable(True)
            while received < count:
                now = time.monotonic()
                if now >= deadline:
                    raise TimeoutError(f"Received {received} of {count} complete tagged spectrum reports")
                if now >= renew_at:
                    transport.renew()
                    renew_at = now + 0.2
                packet = transport.read_packet(pump_idle=pump_idle)
                if not packet:
                    time.sleep(0.001)
                    continue
                result = reassembly.push(packet)
                if result is None:
                    continue
                header, mean, peak = result
                if header.channel != radio.channel or header.tag != tag:
                    continue
                if first_stable_tick is not None and (header.tick - first_stable_tick) % 2**64 >= 2**63:
                    settling_reports += 1
                    continue
                report = {**asdict(header), "mean_power": mean, "peak_power": peak}
                if on_report is not None:
                    on_report(report)
                if retain_reports:
                    reports.append(report)
                received += 1
            status = radio.status()
            if not status["enabled"] or status["tag"] != tag:
                raise RuntimeError("Spectrum mode or tune tag changed during collection")
            if status["fault"]:
                raise RuntimeError("FPGA reported a spectrum buffer scheduling fault")
        finally:
            radio.enable(False)

    # Keep pumping the endpoint briefly so a report accepted before stop
    # can leave the packet gate. The FPGA drops other queued reports.
    drain_deadline = time.monotonic() + 0.5
    while time.monotonic() < drain_deadline:
        packet = transport.read_packet(pump_idle=pump_idle)
        if not packet and not transport.status()["fpga_packet_pending"]:
            break
    else:
        raise TimeoutError("C0 extension did not drain after stop")
    return {
        "reports": reports,
        "report_count": received,
        "incomplete_reports": reassembly.incomplete_reports,
        "settling_reports": settling_reports,
        "radio_status": status,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new spectrum JSON or detection JSON Lines file")
    parser.add_argument("--detect-live", action="store_true", help="write live detections instead of raw spectra")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--fpga", type=Path, required=True, help="decompressed image")
    parser.add_argument("--expect-build-id", required=True)
    parser.add_argument("--frequency", type=float, required=True)
    parser.add_argument("--gain", type=float, required=True)
    parser.add_argument("--bandwidth", type=float, default=56e6)
    parser.add_argument("--clock", default="internal")
    parser.add_argument("--antenna", default="RX2")
    parser.add_argument("--channel", type=int, choices=(0, 1), default=0)
    parser.add_argument("--tag", type=lambda value: int(value, 0))
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=5)
    args = parser.parse_args()

    expected = args.expect_build_id.lower()
    if len(expected) != 16 or any(c not in "0123456789abcdef" for c in expected):
        parser.error("--expect-build-id must contain sixteen hexadecimal digits")
    if not all(math.isfinite(v) for v in (args.frequency, args.gain, args.bandwidth, args.timeout)):
        parser.error("RF settings and timeout must be finite")
    if min(args.frequency, args.bandwidth, args.timeout, args.count) <= 0:
        parser.error("Frequency, bandwidth, timeout and report count must be positive")
    if args.output.exists() or not args.fpga.is_file() or "," in (str(args.fpga.resolve()) + args.serial):
        parser.error("Supply an unused output path and existing FPGA path without commas")
    tag = secrets.randbits(32) if args.tag is None else args.tag
    if not 0 <= tag < 2**32:
        parser.error("Tag must be an unsigned 32-bit value")

    import uhd

    image = fingerprint(args.fpga.resolve())
    device = uhd.usrp.MultiUSRP(
        f"type=b200,serial={args.serial},fpga={image['path']},master_clock_rate={SAMPLE_RATE},enable_user_regs"
    )
    channel = args.channel
    registers = device.get_user_settings_iface(channel)
    identity = read_identity(registers)
    if identity["build_id"] != expected:
        raise SystemExit("Running image ID does not match the requested ID")
    device.set_clock_source(args.clock)
    device.set_rx_rate(SAMPLE_RATE, channel)
    if abs(device.get_master_clock_rate() - SAMPLE_RATE) > 1:
        raise SystemExit("UHD did not select the 56 MHz radio clock")
    tune = device.set_rx_freq(uhd.types.TuneRequest(args.frequency), channel)
    device.set_rx_agc(False, channel)
    device.set_rx_gain(args.gain, channel)
    device.set_rx_bandwidth(args.bandwidth, channel)
    device.set_rx_antenna(args.antenna, channel)
    radio = SpectrumRadio(registers, identity, channel)
    transport = DiagnosticStream(device)
    metadata = {
        "fpga": image, "fpga_build_id": expected, "uhd_version": uhd.__version__,
        "serial": args.serial, "channel": channel, "sample_rate_hz": device.get_master_clock_rate(),
        # The analyser taps samples before the DDC frequency shift.
        "centre_frequency_hz": tune.actual_rf_freq,
        "ddc_centre_frequency_hz": device.get_rx_freq(channel),
        "dsp_frequency_hz": tune.actual_dsp_freq,
        "gain_db": device.get_rx_gain(channel),
        "bandwidth_hz": device.get_rx_bandwidth(channel), "clock_source": device.get_clock_source(),
        "antenna": device.get_rx_antenna(channel), "window": "periodic Hamming", "tag": tag,
    }
    if args.detect_live:
        from spectrum_detector import SignalDetector

        detector = SignalDetector(metadata["centre_frequency_hz"], metadata["sample_rate_hz"])
        with args.output.open("x", buffering=1) as output:
            def emit(event):
                output.write(json.dumps(event, allow_nan=False) + "\n")

            emit({"type": "capture", **metadata})
            result = collect_reports(
                transport, radio, tag, args.count, args.timeout,
                on_report=lambda report: emit({"type": "frame", **detector.frame(report)}),
                retain_reports=False,
            )
            result.pop("reports")
            emit({"type": "complete", **result})
    else:
        result = collect_reports(transport, radio, tag, args.count, args.timeout)
        save_json(args.output, {**metadata, **result})


if __name__ == "__main__":
    main()
