"""Capture one B210 RX channel with UHD timestamps and an IQ sidecar."""

import argparse
import math
from pathlib import Path
from random import Random
import time

import numpy as np

from b210_extension import read_identity, set_rx_cic_mode, set_wideband_rx
from offline_measure import fingerprint, save_json


def receive(stream, types, output, count, rate):
    buffer = np.empty((1, min(count, 65536)), dtype="<c8")
    metadata = types.RXMetadata()
    command = types.StreamCMD(types.StreamMode.start_cont)
    command.stream_now = True
    stored = 0
    expected = None
    gaps = []
    events = []
    errors = []
    no_progress = time.monotonic() + 5
    try:
        stream.issue_stream_cmd(command)
        while stored < count:
            block = buffer[:, :min(count - stored, buffer.shape[1])]
            received = stream.recv(block, metadata, 1.0)
            code = metadata.error_code
            if code == types.RXMetadataErrorCode.overflow:
                events.append({
                    "sample_index": stored + received,
                    "out_of_sequence": metadata.out_of_sequence,
                })
            elif code != types.RXMetadataErrorCode.none:
                raise RuntimeError(f"UHD receive failed at sample {stored}: {metadata.strerror()}")
            if not received:
                if time.monotonic() > no_progress:
                    raise RuntimeError(f"No IQ received for five seconds at sample {stored}")
                continue
            if not metadata.has_time_spec:
                raise RuntimeError(f"Missing UHD timestamp at sample {stored}")
            tick = metadata.time_spec.to_ticks(rate)
            block[0, :received].tofile(output)
            if expected is not None and tick != expected:
                gaps.append(stored)
            expected = tick + received
            stored += received
            no_progress = time.monotonic() + 5
    except (RuntimeError, OSError, KeyboardInterrupt) as error:
        errors.append(f"{type(error).__name__}: {error}".rstrip(": "))
    finally:
        try:
            stream.issue_stream_cmd(types.StreamCMD(types.StreamMode.stop_cont))
        except (RuntimeError, OSError) as error:
            errors.append(f"UHD stop failed: {error}")
    return {
        "sample_count": stored, "requested_sample_count": count,
        "discontinuities": gaps, "overflow_events": events, "capture_errors": errors,
    }


def capture_one(radio, uhd, stream_args, destination, sidecar, count, rate):
    destination.mkdir()
    stream = radio.get_rx_stream(stream_args)
    with (destination / "capture.iq").open("xb") as output:
        result = receive(stream, uhd.types, output, count, rate)
    save_json(destination / "capture.json", {**sidecar, **result})
    if result["capture_errors"]:
        raise SystemExit(f"Capture failed. See {destination / 'capture.json'}.")


def capture_cic_pairs(radio, uhd, stream_args, destination, sidecar, count, rate,
                      registers, identity, pairs, seed):
    selector = Random(seed)
    destination.mkdir()
    order = []
    for pair in range(1, pairs + 1):
        modes = ["vendor", "rne"]
        selector.shuffle(modes)
        order.extend({"pair": pair, "position": position, "mode": mode,
                      "directory": f"{pair:03d}-{position}-{mode}"}
                     for position, mode in enumerate(modes, 1))
    save_json(destination / "capture-order.json", {
        "seed": seed, "pair_count": pairs, "order": order,
    })
    for entry in order:
        mode = entry["mode"]
        set_rx_cic_mode(registers, identity, mode)
        capture_one(radio, uhd, stream_args, destination / entry["directory"], {
            **sidecar, "fpga_build_id": identity["build_id"], "rx_cic_mode": mode,
            "rx_cic_pair": entry["pair"], "rx_cic_position": entry["position"],
            "rx_cic_order_seed": seed,
        }, count, rate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for capture.iq and capture.json")
    parser.add_argument("--fpga", required=True, type=Path, help="decompressed B210 image")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--stimulus-id", required=True)
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--rate", type=float, required=True)
    parser.add_argument("--frequency", type=float, required=True)
    parser.add_argument("--lo-offset", type=float, help="request an RF LO offset in Hz")
    parser.add_argument("--gain", type=float, required=True)
    parser.add_argument("--bandwidth", type=float, required=True)
    parser.add_argument("--channel", type=int, choices=(0, 1), default=0)
    parser.add_argument("--antenna", default="RX2")
    parser.add_argument("--clock", default="internal")
    parser.add_argument("--dc-tracking", choices=("default", "on", "off"), default="default",
                        help="UHD automatic RF frontend DC correction")
    parser.add_argument("--rx-cic-pairs", type=int, help="capture this many randomised vendor/RNE pairs")
    parser.add_argument("--rx-cic-seed", type=int, default=210)
    parser.add_argument("--wideband-rx", choices=("off", "on"), help="use the 56 MS/s D4 profile")
    parser.add_argument("--expect-build-id", help="running FPGA build identity for extension controls")
    args = parser.parse_args()
    wideband = args.wideband_rx is not None
    extension = wideband or args.rx_cic_pairs is not None
    if args.rx_cic_pairs is not None and args.rx_cic_pairs < 1:
        parser.error("--rx-cic-pairs must be positive")
    if extension:
        build_id = args.expect_build_id
        if not build_id or len(build_id) != 16 or any(c not in "0123456789abcdefABCDEF" for c in build_id):
            parser.error("Extension controls require a 16-digit hexadecimal --expect-build-id")
    elif args.expect_build_id is not None:
        parser.error("--expect-build-id requires --rx-cic-pairs or --wideband-rx")
    if wideband and args.rate != 56e6:
        parser.error("--wideband-rx requires --rate 56000000")
    settings = (args.rate, args.frequency, args.gain, args.bandwidth)
    if (args.samples <= 0 or min(args.rate, args.frequency, args.bandwidth) <= 0
            or not all(map(math.isfinite, settings))):
        parser.error("Supply positive sample count, rate, frequency and bandwidth, and finite gain")
    if args.lo_offset is not None and not math.isfinite(args.lo_offset):
        parser.error("Supply a finite LO offset")
    image = args.fpga.resolve()
    if "," in str(image) or "," in args.serial:
        parser.error("The FPGA path and serial must not contain commas")
    if args.output.exists():
        parser.error("Output directory already exists")

    import uhd

    image_hash = fingerprint(image)["sha256"]
    device_args = f"type=b200,serial={args.serial},fpga={image}"
    if extension:
        device_args += ",enable_user_regs"
    if wideband:
        device_args += ",master_clock_rate=56000000"
    radio = uhd.usrp.MultiUSRP(device_args)
    channel = args.channel
    if extension:
        registers = radio.get_user_settings_iface(channel)
        identity = read_identity(registers)
        if identity["build_id"] != args.expect_build_id.lower():
            raise SystemExit("Running image ID does not match the requested ID")
    radio.set_clock_source(args.clock)
    radio.set_rx_rate(args.rate, channel)
    tune_request = (uhd.types.TuneRequest(args.frequency) if args.lo_offset is None
                    else uhd.types.TuneRequest(args.frequency, args.lo_offset))
    tune = radio.set_rx_freq(tune_request, channel)
    radio.set_rx_agc(False, channel)
    radio.set_rx_gain(args.gain, channel)
    radio.set_rx_bandwidth(args.bandwidth, channel)
    radio.set_rx_antenna(args.antenna, channel)
    if args.dc_tracking != "default":
        radio.set_rx_dc_offset(enb=args.dc_tracking == "on", chan=channel)
    rate = radio.get_rx_rate(channel)
    master_rate = radio.get_master_clock_rate()
    wideband_state = None
    if wideband:
        if any(not math.isclose(value, 56e6, rel_tol=0, abs_tol=1) for value in (rate, master_rate)):
            raise SystemExit("UHD did not configure a 56 MHz master clock and 56 MS/s RX rate")
        requested = args.wideband_rx == "on"
        wideband_state = set_wideband_rx(registers, identity, requested)
        if wideband_state["active"] != requested:
            raise SystemExit("Wideband mode did not take effect at the verified full sample rate")
    stream_args = uhd.usrp.StreamArgs("fc32", "sc16")
    stream_args.channels = [channel]
    sidecar = {
        "format": "cf32", "byte_order": "little", "iq_order": "IQ", "channels": 1,
        "device_channel": channel, "sample_rate_hz": rate,
        "full_scale": 1.0, "origin": "hardware", "centre_frequency_hz": radio.get_rx_freq(channel),
        "actual_rf_frequency_hz": tune.actual_rf_freq, "actual_dsp_frequency_hz": tune.actual_dsp_freq,
        "gain_db": radio.get_rx_gain(channel), "analogue_bandwidth_hz": radio.get_rx_bandwidth(channel),
        "clock_source": radio.get_clock_source(), "uhd_version": uhd.__version__,
        "master_clock_rate_hz": master_rate,
        "automatic_gain_control_requested": False, "dc_tracking_requested": args.dc_tracking,
        "fpga_sha256": image_hash, "device_serial": args.serial,
        "antenna": radio.get_rx_antenna(channel), "stimulus_id": args.stimulus_id,
    }
    if args.lo_offset is not None:
        sidecar["lo_offset_requested_hz"] = args.lo_offset
    if wideband_state is not None:
        sidecar["fpga_build_id"] = identity["build_id"]
        sidecar["wideband_rx"] = {
            **wideband_state,
            "added_pipeline_radio_clocks": 7 if wideband_state["active"] else 0,
            "group_delay_output_samples": 16 if wideband_state["active"] else 0,
        }
    if args.rx_cic_pairs is None:
        capture_one(radio, uhd, stream_args, args.output, sidecar, args.samples, rate)
    else:
        capture_cic_pairs(radio, uhd, stream_args, args.output, sidecar, args.samples, rate,
                          registers, identity, args.rx_cic_pairs, args.rx_cic_seed)


if __name__ == "__main__":
    main()
