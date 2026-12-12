"""Capture one or two B210 RX channels with UHD timestamps and an IQ sidecar."""

import argparse
import math
from pathlib import Path
from random import Random
import time

import numpy as np

from b210_extension import (
    ADC_MONITOR_CAPABILITY, configure_adc_monitor, read_adc_snapshot, read_identity,
    set_rx_cic_mode, set_wideband_rx,
)
from clock_corrected_tune import tune_with_clock_measurement
from gnss_clock_measure import REFERENCE_CLOCK_CAPABILITY, measure_device_clocks
from offline_measure import fingerprint, save_json


def receive(stream, types, output, count, rate, *, start_time=None, first_timeout=1.0, channels=1):
    capacity = min(count, 65536)
    buffer = np.empty(channels * capacity, dtype="<c8")
    metadata = types.RXMetadata()
    command = types.StreamCMD(types.StreamMode.start_cont)
    command.stream_now = start_time is None
    if start_time is not None:
        command.time_spec = types.TimeSpec(start_time)
    stored = 0
    first_tick = None
    expected = None
    gaps = []
    events = []
    errors = []
    no_progress = time.monotonic() + first_timeout + 4
    try:
        stream.issue_stream_cmd(command)
        while stored < count:
            limit = min(count - stored, capacity)
            block = buffer[:channels * limit].reshape(channels, limit)
            received = stream.recv(block, metadata, first_timeout if stored == 0 else 1.0)
            if not 0 <= received <= limit:
                raise RuntimeError(f"Invalid UHD receive count at sample {stored}: {received}")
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
            block[:, :received].T.tofile(output)
            if first_tick is None:
                first_tick = tick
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
        "first_device_sample_tick": first_tick,
        "discontinuities": gaps, "overflow_events": events, "capture_errors": errors,
    }


def capture_one(radio, uhd, stream_args, destination, sidecar, count, rate,
                *, adc=None, identity=None, stream=None, start_time=None, first_timeout=1.0, channels=1):
    destination.mkdir()
    if stream is None:
        stream = radio.get_rx_stream(stream_args)
    sidecar = dict(sidecar)
    if callable(getattr(type(stream), "get_stream_info", None)):
        sidecar["rx_stream_info"] = []
        for index, device_channel in enumerate(stream_args.channels):
            entry = {"stream_index": index, "device_channel": device_channel}
            try:
                entry["info"] = stream.get_stream_info(index).to_dict()
            except (RuntimeError, ValueError) as error:
                entry["error"] = str(error)
            sidecar["rx_stream_info"].append(entry)
    if adc is not None:
        configure_adc_monitor(adc, "off")
        configure_adc_monitor(adc, "clear")
        enable_requested_ns = time.monotonic_ns()
    try:
        if adc is not None:
            configure_adc_monitor(adc, "on")
        with (destination / "capture.iq").open("xb") as output:
            result = receive(stream, uhd.types, output, count, rate, start_time=start_time,
                             first_timeout=first_timeout, channels=channels)
    finally:
        if adc is not None:
            try:
                configure_adc_monitor(adc, "off")
                disable_confirmed_ns = time.monotonic_ns()
                sidecar["adc_telemetry"] = {
                    **read_adc_snapshot(adc, identity), "build_id": identity["build_id"],
                    "enable_requested_monotonic_ns": enable_requested_ns,
                    "disable_confirmed_monotonic_ns": disable_confirmed_ns,
                }
            except (OSError, RuntimeError, ValueError) as error:
                sidecar["adc_telemetry_error"] = str(error)
    save_json(destination / "capture.json", {**sidecar, **result})
    if result["capture_errors"] or "adc_telemetry_error" in sidecar:
        raise SystemExit(f"Capture failed. See {destination / 'capture.json'}.")


def capture_cic_pairs(radio, uhd, stream_args, destination, sidecar, count, rate,
                      registers, identity, pairs, seed, *, adc=None):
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
        }, count, rate, adc=adc, identity=identity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for capture.iq and capture.json")
    parser.add_argument("--fpga", required=True, type=Path, help="decompressed B210 image")
    parser.add_argument("--fx3", type=Path, help="explicit B2xx FX3 firmware image")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--stimulus-id", required=True)
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--rate", type=float, required=True)
    parser.add_argument("--frequency", type=float, required=True)
    parser.add_argument("--lo-offset", type=float, help="request an RF LO offset in Hz")
    parser.add_argument("--gain", type=float, required=True)
    parser.add_argument("--bandwidth", type=float, required=True)
    channel_group = parser.add_mutually_exclusive_group()
    channel_group.add_argument("--channel", type=int, choices=(0, 1), default=0)
    channel_group.add_argument("--dual-channel", action="store_true",
                               help="record both RX channels interleaved in order 0, 1")
    parser.add_argument("--antenna", default="RX2")
    parser.add_argument("--clock", default="internal")
    parser.add_argument("--time-source", help="UHD time source, e.g. external")
    parser.add_argument("--start-time", type=float, help="scheduled start in UHD device seconds")
    parser.add_argument("--dc-tracking", choices=("default", "on", "off"), default="default",
                        help="UHD automatic RF frontend DC correction")
    parser.add_argument("--rx-cic-pairs", type=int, help="capture this many randomised vendor/RNE pairs")
    parser.add_argument("--rx-cic-seed", type=int, default=210)
    parser.add_argument("--wideband-rx", choices=("off", "on"), help="use the 56 MS/s D4 profile")
    parser.add_argument("--expect-build-id", help="running FPGA build identity for extension controls")
    parser.add_argument("--expect-adc-build-id",
                        help="verify the F5 image and record its ADC snapshot with the capture")
    parser.add_argument("--clock-correction-build-id", help="opt in to fresh GNSS clock correction using this FPGA build ID")
    parser.add_argument("--clock-correction-intervals", type=int, default=20)
    parser.add_argument("--clock-correction-timeout", type=float, default=60)
    parser.add_argument("--pps-edge-bound-ns", type=float, help="known PPS edge uncertainty in ns")
    args = parser.parse_args()
    wideband = args.wideband_rx is not None
    dsp_requested = wideband or args.rx_cic_pairs is not None
    if args.rx_cic_pairs is not None and args.rx_cic_pairs < 1:
        parser.error("--rx-cic-pairs must be positive")
    if dsp_requested and not args.expect_build_id:
        parser.error("--rx-cic-pairs and --wideband-rx require --expect-build-id")
    if not dsp_requested and args.expect_build_id is not None:
        parser.error("--expect-build-id requires --rx-cic-pairs or --wideband-rx")
    if wideband and args.rate != 56e6:
        parser.error("--wideband-rx requires --rate 56000000")
    adc_id = args.expect_adc_build_id
    correction_id = args.clock_correction_build_id
    expected_ids = set()
    for flag, value in (
        ("--expect-build-id", args.expect_build_id),
        ("--expect-adc-build-id", adc_id),
        ("--clock-correction-build-id", correction_id),
    ):
        if value is not None:
            if len(value) != 16 or any(c not in "0123456789abcdefABCDEF" for c in value):
                parser.error(f"{flag} must have 16 hexadecimal digits")
            expected_ids.add(value.lower())
    if len(expected_ids) > 1:
        parser.error("Extension controls must use the same running build ID")
    expected_id = next(iter(expected_ids), None)
    if args.dual_channel and expected_id:
        parser.error("Dual-channel capture currently requires stock RX settings without extension options")
    if args.rx_cic_pairs is not None and args.start_time is not None:
        parser.error("An absolute start time applies only to a single capture")
    if correction_id:
        if args.clock_correction_intervals < 2:
            parser.error("clock correction requires at least two PPS intervals")
        if not math.isfinite(args.clock_correction_timeout) or args.clock_correction_timeout <= 0:
            parser.error("clock correction timeout must be finite and positive")
        if args.pps_edge_bound_ns is None or not 0 <= args.pps_edge_bound_ns < 1e9:
            parser.error("clock correction requires --pps-edge-bound-ns in [0, 1e9)")
    settings = (args.rate, args.frequency, args.gain, args.bandwidth)
    if (args.samples <= 0 or min(args.rate, args.frequency, args.bandwidth) <= 0
            or not all(map(math.isfinite, settings))):
        parser.error("Supply positive sample count, rate, frequency and bandwidth, and finite gain")
    if args.lo_offset is not None and not math.isfinite(args.lo_offset):
        parser.error("Supply a finite LO offset")
    if args.start_time is not None and not math.isfinite(args.start_time):
        parser.error("Supply a finite device start time")
    image = args.fpga.resolve()
    if any("," in str(value) for value in (image, args.serial, args.fx3)):
        parser.error("The FPGA path, FX3 path and serial must not contain commas")
    if args.output.exists():
        parser.error("Output directory already exists")

    capture(args, expected_id=expected_id)


def capture(args, *, expected_id="", radio=None):
    import uhd

    wideband = getattr(args, "wideband_rx", None) is not None
    pairs = getattr(args, "rx_cic_pairs", None)
    adc_id = args.expect_adc_build_id
    correction_id = args.clock_correction_build_id
    image = args.fpga.resolve()
    image_hash = fingerprint(image)["sha256"]
    device_args = f"type=b200,serial={args.serial},fpga={image}"
    fx3 = getattr(args, "fx3", None)
    if fx3 is not None:
        fx3 = fx3.resolve()
        device_args += f",fw={fx3}"
        fx3_hash = fingerprint(fx3)["sha256"]
    if expected_id:
        device_args += ",enable_user_regs"
    if wideband:
        device_args += ",master_clock_rate=56000000"
    owns_radio = radio is None
    if owns_radio:
        radio = uhd.usrp.MultiUSRP(device_args)
    channel = args.channel
    channels = [0, 1] if args.dual_channel else [channel]
    adc = None
    if expected_id:
        registers = radio.get_user_settings_iface(channel)
        identity = read_identity(registers)
        if identity["build_id"] != expected_id:
            raise SystemExit("Running image ID does not match the requested image ID")
        capabilities = int(identity["capabilities"], 16)
        if adc_id:
            if not capabilities & ADC_MONITOR_CAPABILITY:
                raise SystemExit("Image does not advertise ADC telemetry")
            adc = registers
        if correction_id and not capabilities & REFERENCE_CLOCK_CAPABILITY:
            raise SystemExit("Image does not advertise GNSS clock measurement")

    if owns_radio:
        radio.set_clock_source(args.clock)
        if args.time_source is not None:
            radio.set_time_source(args.time_source)
    for rx in channels:
        radio.set_rx_rate(args.rate, rx)
    tuning = {}
    correction = None
    if correction_id:
        measurement = measure_device_clocks(
            registers, radio.get_master_clock_rate(), args.clock_correction_intervals,
            args.clock_correction_timeout, args.pps_edge_bound_ns,
        )
        tune = tune_with_clock_measurement(
            radio, uhd.types, "rx", channel, args.frequency, measurement,
            lo_offset_hz=args.lo_offset or 0.0,
        )
        correction = {"build_id": expected_id, "measurement": measurement, "tuning": tune}
        rf_hz, dsp_hz = tune["nominal_rf_hz"], tune["nominal_dsp_hz"]
    else:
        for rx in channels:
            request = (uhd.types.TuneRequest(args.frequency) if args.lo_offset is None
                       else uhd.types.TuneRequest(args.frequency, args.lo_offset))
            tune = radio.set_rx_freq(request, rx)
            tuning[rx] = (tune.actual_rf_freq, tune.actual_dsp_freq)
        rf_hz, dsp_hz = tuning[channel]
    for rx in channels:
        radio.set_rx_agc(False, rx)
        radio.set_rx_gain(args.gain, rx)
        radio.set_rx_bandwidth(args.bandwidth, rx)
        radio.set_rx_antenna(args.antenna, rx)
        if args.dc_tracking != "default":
            radio.set_rx_dc_offset(enb=args.dc_tracking == "on", chan=rx)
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
    stream_args.channels = channels
    stream = radio.get_rx_stream(stream_args) if pairs is None else None
    per_channel = None
    if args.dual_channel:
        per_channel = [{
            "device_channel": rx, "sample_rate_hz": radio.get_rx_rate(rx),
            "centre_frequency_hz": radio.get_rx_freq(rx),
            "actual_rf_frequency_hz": tuning[rx][0], "actual_dsp_frequency_hz": tuning[rx][1],
            "gain_db": radio.get_rx_gain(rx), "analogue_bandwidth_hz": radio.get_rx_bandwidth(rx),
            "antenna": radio.get_rx_antenna(rx),
        } for rx in channels]
        for key in ("sample_rate_hz", "centre_frequency_hz", "actual_rf_frequency_hz",
                    "actual_dsp_frequency_hz"):
            if per_channel[0][key] != per_channel[1][key]:
                raise SystemExit(f"Dual-channel receive readbacks differ in {key}")
    sidecar = {
        "format": "cf32", "byte_order": "little", "iq_order": "IQ", "channels": len(channels),
        "device_channel": channel, "sample_rate_hz": rate,
        "full_scale": 1.0, "origin": "hardware", "centre_frequency_hz": radio.get_rx_freq(channel),
        "actual_rf_frequency_hz": rf_hz, "actual_dsp_frequency_hz": dsp_hz,
        "gain_db": radio.get_rx_gain(channel), "analogue_bandwidth_hz": radio.get_rx_bandwidth(channel),
        "clock_source": radio.get_clock_source(), "uhd_version": uhd.__version__,
        "master_clock_rate_hz": master_rate,
        "automatic_gain_control_requested": False, "dc_tracking_requested": args.dc_tracking,
        "fpga_sha256": image_hash, "device_serial": args.serial,
        "antenna": radio.get_rx_antenna(channel), "stimulus_id": args.stimulus_id,
    }
    if fx3 is not None:
        sidecar["fx3_requested_sha256"] = fx3_hash
    if per_channel is not None:
        sidecar["device_channels"] = channels
        sidecar["rx_channel_settings"] = per_channel
    if args.lo_offset is not None:
        sidecar["lo_offset_requested_hz"] = args.lo_offset
    if correction is not None:
        sidecar["clock_correction"] = correction
    if wideband_state is not None:
        sidecar["fpga_build_id"] = identity["build_id"]
        sidecar["wideband_rx"] = {
            **wideband_state,
            "added_pipeline_radio_clocks": 7 if wideband_state["active"] else 0,
            "group_delay_output_samples": 16 if wideband_state["active"] else 0,
        }
    if args.time_source is not None:
        sidecar["time_source"] = radio.get_time_source()
    first_timeout = 1.0
    if args.start_time is not None:
        delay = args.start_time - radio.get_time_now().get_real_secs()
        if delay <= 0:
            raise ValueError("Scheduled RX start must be in the future")
        first_timeout = delay + 1.0
        sidecar["device_start_seconds"] = args.start_time
    if pairs is None:
        capture_one(radio, uhd, stream_args, args.output, sidecar, args.samples, rate,
                    adc=adc, identity=identity if adc is not None else None,
                    stream=stream, start_time=args.start_time, first_timeout=first_timeout,
                    channels=len(channels))
    else:
        capture_cic_pairs(radio, uhd, stream_args, args.output, sidecar, args.samples, rate,
                          registers, identity, pairs, args.rx_cic_seed, adc=adc)


if __name__ == "__main__":
    main()
