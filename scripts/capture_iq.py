"""Capture one B210 RX channel with UHD timestamps and an IQ sidecar."""

import argparse
import math
from pathlib import Path
import time

import numpy as np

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
    args = parser.parse_args()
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
    radio = uhd.usrp.MultiUSRP(f"type=b200,serial={args.serial},fpga={image}")
    channel = args.channel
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
    stream_args = uhd.usrp.StreamArgs("fc32", "sc16")
    stream_args.channels = [channel]
    stream = radio.get_rx_stream(stream_args)
    sidecar = {
        "format": "cf32", "byte_order": "little", "iq_order": "IQ", "channels": 1,
        "device_channel": channel, "sample_rate_hz": rate,
        "full_scale": 1.0, "origin": "hardware", "centre_frequency_hz": radio.get_rx_freq(channel),
        "actual_rf_frequency_hz": tune.actual_rf_freq, "actual_dsp_frequency_hz": tune.actual_dsp_freq,
        "gain_db": radio.get_rx_gain(channel), "analogue_bandwidth_hz": radio.get_rx_bandwidth(channel),
        "clock_source": radio.get_clock_source(), "uhd_version": uhd.__version__,
        "master_clock_rate_hz": radio.get_master_clock_rate(),
        "automatic_gain_control_requested": False, "dc_tracking_requested": args.dc_tracking,
        "fpga_sha256": image_hash, "device_serial": args.serial,
        "antenna": radio.get_rx_antenna(channel), "stimulus_id": args.stimulus_id,
    }
    if args.lo_offset is not None:
        sidecar["lo_offset_requested_hz"] = args.lo_offset
    args.output.mkdir()
    with (args.output / "capture.iq").open("xb") as output:
        result = receive(stream, uhd.types, output, args.samples, rate)
    save_json(args.output / "capture.json", {**sidecar, **result})
    if result["capture_errors"]:
        raise SystemExit("Capture failed. See capture.json for recorded data and errors.")


if __name__ == "__main__":
    main()
