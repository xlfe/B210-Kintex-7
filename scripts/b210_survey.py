"""Capture a C2b survey through the C2a spectrum extension."""

import argparse
import math
from pathlib import Path
import secrets

from b210_c0_probe import DiagnosticStream
from b210_extension import read_identity
from b210_spectrum import SAMPLE_RATE, SpectrumRadio, collect_reports
from offline_measure import fingerprint, save_json
from replay_survey import replay
from survey_reference import tune_centres


def capture_sweep(device, types, radio, transport, centres, rate, settling_ticks,
                  output, metadata, *, count, timeout, first_tag):
    entries = []
    for index, requested in enumerate(centres):
        tag = (first_tag + index) % 2**32
        tuned = device.set_rx_freq(types.TuneRequest(requested), radio.channel)
        tick = device.get_time_now().to_ticks(rate) % 2**64
        stable_tick = (tick + settling_ticks) % 2**64
        captured = collect_reports(transport, radio, tag, count, timeout, first_stable_tick=stable_tick)
        path = f"tune-{index:04d}.json"
        save_json(output / path, {
            **metadata, **captured, "tag": tag,
            "requested_frequency_hz": requested,
            "centre_frequency_hz": tuned.actual_rf_freq,
            "ddc_centre_frequency_hz": device.get_rx_freq(radio.channel),
            "post_tune_tick": tick,
            "first_stable_tick": stable_tick,
        })
        entries.append({"path": path, "first_stable_tick": stable_tick})
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new survey directory")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--fpga", type=Path, required=True)
    parser.add_argument("--expect-build-id", required=True)
    parser.add_argument("--low", type=float, required=True)
    parser.add_argument("--high", type=float, required=True)
    parser.add_argument("--points", type=int, required=True)
    parser.add_argument("--gain", type=float, required=True)
    parser.add_argument("--bandwidth", type=float, default=56e6)
    parser.add_argument("--clock", default="internal")
    parser.add_argument("--antenna", default="RX2")
    parser.add_argument("--channel", type=int, choices=(0, 1), default=0)
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--settling-ticks", type=int, required=True, help="measured guard from post-tune readback")
    args = parser.parse_args()
    expected = args.expect_build_id.lower()
    if len(expected) != 16 or any(char not in "0123456789abcdef" for char in expected):
        parser.error("Supply a 16-digit FPGA build ID")
    if (not 70e6 <= args.low < args.high <= 6e9 or args.points < 2
            or not all(math.isfinite(value) for value in (args.gain, args.bandwidth, args.timeout))
            or min(args.bandwidth, args.timeout, args.count) <= 0
            or not 0 <= args.settling_ticks < 2**63):
        parser.error("Invalid survey range, grid, RF settings, timeout or settling guard")
    if args.output.exists() or not args.fpga.is_file() or "," in str(args.fpga.resolve()) + args.serial:
        parser.error("Supply an unused output path and an existing FPGA path without commas")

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
    radio = SpectrumRadio(registers, identity, channel)
    transport = DiagnosticStream(device)
    device.set_clock_source(args.clock)
    device.set_rx_rate(SAMPLE_RATE, channel)
    rate = device.get_master_clock_rate()
    if abs(rate - SAMPLE_RATE) > 1:
        raise SystemExit("UHD did not select the 56 MHz radio clock")
    device.set_rx_agc(False, channel)
    device.set_rx_gain(args.gain, channel)
    device.set_rx_bandwidth(args.bandwidth, channel)
    device.set_rx_antenna(args.antenna, channel)
    metadata = {
        "fpga": image, "fpga_build_id": expected, "uhd_version": uhd.__version__,
        "serial": args.serial, "channel": channel, "sample_rate_hz": rate,
        "gain_db": device.get_rx_gain(channel), "bandwidth_hz": device.get_rx_bandwidth(channel),
        "clock_source": device.get_clock_source(), "antenna": device.get_rx_antenna(channel),
        "window": "periodic Hamming",
    }

    centres = tune_centres(args.low, args.high, rate)
    args.output.mkdir()
    entries = capture_sweep(
        device, uhd.types, radio, transport, centres, rate, args.settling_ticks,
        args.output, metadata, count=args.count, timeout=args.timeout, first_tag=secrets.randbits(32),
    )
    manifest = args.output / "sweep.json"
    save_json(manifest, {
        "low_hz": args.low, "high_hz": args.high, "points": args.points, "captures": entries,
        "settling_ticks": args.settling_ticks,
    })
    replay(manifest, args.output / "stitched.csv")


if __name__ == "__main__":
    main()
