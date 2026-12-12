"""Prepare IQ offline and transmit it through an explicitly armed UHD bench."""

import argparse
import json
import math
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

from offline_measure import capture_blocks, fingerprint, save_json, validate_capture_metadata


BLOCK_SAMPLES = 65536


def stimulus_blocks(spec):
    count = spec["sample_count"]
    rate = spec["sample_rate_hz"]
    amplitude = spec["amplitude_fs"]
    offsets = spec["offsets_hz"]
    kind = spec["kind"]
    if type(count) is not int or count <= 0 or not math.isfinite(rate) or rate <= 0:
        raise ValueError("Supply a positive sample count and finite sample rate")
    if not 0 < amplitude <= 1:
        raise ValueError("Amplitude must be positive and at most full scale")
    if kind not in ("tone", "sweep", "multitone", "burst"):
        raise ValueError("Unknown stimulus kind")
    if (not offsets or any(not abs(offset) < rate / 2 for offset in offsets)
            or (kind != "multitone" and len(offsets) != (2 if kind == "sweep" else 1))):
        raise ValueError("Supply the requested tone frequencies strictly inside Nyquist")

    if kind == "burst":
        first, length = spec["burst_start_sample"], spec["burst_sample_count"]
        if type(first) is not int or type(length) is not int or not 0 <= first < first + length <= count:
            raise ValueError("The burst must fit within the recording")
    for start in range(0, count, BLOCK_SAMPLES):
        n = np.arange(start, min(start + BLOCK_SAMPLES, count), dtype=np.float64)
        if kind == "sweep":
            slope = (offsets[1] - offsets[0]) / count
            cycles = (offsets[0] * n + 0.5 * slope * n**2) / rate
            values = np.exp(2j * np.pi * cycles)
        else:
            values = sum(np.exp(2j * np.pi * (offset / rate) * n) for offset in offsets) / len(offsets)
        if kind == "burst":
            values[(n < first) | (n >= first + length)] = 0
        yield np.asarray(amplitude * values, dtype="<c8")


def prepare(spec_path, output):
    spec = json.loads(spec_path.read_text())
    blocks = stimulus_blocks(spec)
    first = next(blocks)
    output.mkdir()
    iq_path = output / "stimulus.iq"
    with iq_path.open("wb") as file:
        first.tofile(file)
        for block in blocks:
            block.tofile(file)
    save_json(output / "stimulus.json", {
        "origin": "synthetic", "format": "cf32", "byte_order": "little",
        "iq_order": "IQ", "channels": 1, "sample_count": spec["sample_count"],
        "sample_rate_hz": spec["sample_rate_hz"], "full_scale": 1,
        "discontinuities": [], "generator": spec, "seed": None,
        "specification": fingerprint(spec_path), "iq": fingerprint(iq_path),
    })


def prepare_vector(vector, output, rate, amplitude):
    source = vector / "capture.iq"
    sidecar = vector / "capture.json"
    metadata = json.loads(sidecar.read_text())
    validate_capture_metadata(metadata)
    source_identity = fingerprint(source)
    if source_identity["sha256"] != metadata["iq_sha256"]:
        raise ValueError("Fixture IQ does not match its sidecar")
    if metadata["origin"] != "synthetic" or metadata["channels"] != 1 or metadata["discontinuities"]:
        raise ValueError("Playback requires a contiguous, single-channel synthetic fixture")
    if not 0 < amplitude <= 1:
        raise ValueError("Amplitude must be positive and at most full scale")
    fixture_rate = metadata["sample_rate_hz"]
    ratio = rate / fixture_rate
    if not 1 <= ratio <= 128 or not ratio.is_integer():
        raise ValueError("Playback rate must be 1–128 times the fixture rate, with an integer ratio")
    values = np.concatenate([
        block for _, block in capture_blocks(source, metadata, 0, BLOCK_SAMPLES)
    ])
    if ratio != 1:
        values = resample_poly(values, int(ratio), 1)
    peak = np.max(abs(values))
    if peak <= 0:
        raise ValueError("Fixture has no nonzero samples")

    output.mkdir()
    iq_path = output / "stimulus.iq"
    np.asarray(values * (amplitude / peak), dtype="<c8").tofile(iq_path)
    identity = fingerprint(iq_path)
    save_json(output / "stimulus.json", {
        **metadata, "format": "cf32", "byte_order": "little", "iq_order": "IQ",
        "full_scale": 1, "sample_count": values.size, "sample_rate_hz": rate,
        "iq_sha256": identity["sha256"],
        "iq": identity, "source_fixture": source_identity,
        "source_sidecar": fingerprint(sidecar), "source_sample_rate_hz": fixture_rate,
        "truth": {**metadata["truth"], "sample_index_scale": int(ratio)},
        "peak_amplitude_fs": amplitude,
    })


def send_blocks(stream, types, blocks, start_time):
    metadata = types.TXMetadata()
    metadata.start_of_burst = True
    if start_time is not None:
        metadata.has_time_spec = True
        metadata.time_spec = types.TimeSpec(start_time)
    count = 0
    try:
        for samples in blocks:
            offset = 0
            while offset < samples.size:
                sent = stream.send(samples[None, offset:], metadata, 1.0)
                if not 0 < sent <= samples.size - offset:
                    raise RuntimeError("UHD did not complete a valid TX write")
                metadata.start_of_burst = False
                metadata.has_time_spec = False
                offset += sent
                count += sent
    finally:
        if count:
            end = types.TXMetadata()
            end.end_of_burst = True
            stream.send(np.empty((1, 0), dtype=np.complex64), end, 1.0)
    return count


def transmit(args, *, radio=None):
    iq = args.stimulus / "stimulus.iq"
    meta = args.stimulus / "stimulus.json"
    metadata = json.loads(meta.read_text())
    identity = fingerprint(iq)
    if identity["sha256"] != metadata["iq"]["sha256"]:
        raise ValueError("Stimulus IQ does not match its sidecar")
    if not args.arm:
        raise SystemExit("TX is disarmed. Review the bench setup and pass --arm to transmit.")
    if (not all(map(math.isfinite, (args.frequency, args.gain))) or args.frequency <= 0
            or (args.start_time is not None and not math.isfinite(args.start_time))):
        raise ValueError("Supply a positive centre frequency, finite gain and finite optional start time")
    image = args.fpga.resolve()
    fx3 = getattr(args, "fx3", None)
    if fx3 is not None:
        fx3 = fx3.resolve()
    if any("," in str(value) for value in (image, args.serial, fx3)):
        raise ValueError("The FPGA path, FX3 path and serial must not contain commas")
    device_args = f"type=b200,serial={args.serial},fpga={image}"
    if fx3 is not None:
        device_args += f",fw={fx3}"
        fx3_hash = fingerprint(fx3)["sha256"]
    image_hash = fingerprint(image)["sha256"]
    blocks = capture_blocks(iq, metadata, 0, BLOCK_SAMPLES)
    first = next(blocks)

    import uhd

    args.output.mkdir()
    if radio is None:
        radio = uhd.usrp.MultiUSRP(device_args)
        radio.set_clock_source(args.clock)
        radio.set_time_source(args.time_source)
    radio.set_tx_rate(metadata["sample_rate_hz"], args.channel)
    radio.set_tx_freq(uhd.types.TuneRequest(args.frequency), args.channel)
    radio.set_tx_gain(args.gain, args.channel)
    rate = radio.get_tx_rate(args.channel)
    if rate != metadata["sample_rate_hz"]:
        raise ValueError(f"UHD TX rate {rate} differs from the stimulus sample rate")
    if args.start_time is not None and args.start_time <= radio.get_time_now().get_real_secs():
        raise ValueError("Scheduled TX start must be in the future")
    stream_args = uhd.usrp.StreamArgs("fc32", "sc16")
    stream_args.channels = [args.channel]
    stream = radio.get_tx_stream(stream_args)
    sidecar = {
        "stimulus": identity, "stimulus_sidecar": fingerprint(meta),
        "requested_sample_count": metadata["sample_count"],
        "fpga_sha256": image_hash, "uhd_version": uhd.__version__,
        "device_serial": args.serial, "device_channel": args.channel,
        "sample_rate_hz": rate, "centre_frequency_hz": radio.get_tx_freq(args.channel),
        "gain_db": radio.get_tx_gain(args.channel), "clock_source": radio.get_clock_source(),
        "time_source": radio.get_time_source(), "device_start_seconds": args.start_time,
    }

    if fx3 is not None:
        sidecar["fx3_requested_sha256"] = fx3_hash

    def tx_samples():
        yield first[1].astype(np.complex64)
        for _, samples in blocks:
            yield samples.astype(np.complex64)

    sent = send_blocks(stream, uhd.types, tx_samples(), args.start_time)
    save_json(args.output / "transmit.json", {**sidecar, "host_samples_accepted": sent})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    generate = actions.add_parser("prepare", help="generate IQ without connecting to UHD")
    generate.add_argument("spec", type=Path)
    generate.add_argument("output", type=Path)
    vector = actions.add_parser("prepare-vector", help="convert a T2 vector offline")
    vector.add_argument("vector", type=Path)
    vector.add_argument("output", type=Path)
    vector.add_argument("--rate", type=int, required=True)
    vector.add_argument("--amplitude", type=float, required=True)
    tx = actions.add_parser("transmit", help="send prepared IQ on the bench")
    tx.add_argument("stimulus", type=Path)
    tx.add_argument("output", type=Path)
    tx.add_argument("--fpga", type=Path, required=True)
    tx.add_argument("--fx3", type=Path, help="explicit B2xx FX3 firmware image")
    tx.add_argument("--serial", required=True)
    tx.add_argument("--frequency", type=float, required=True)
    tx.add_argument("--gain", type=float, required=True)
    tx.add_argument("--channel", type=int, choices=(0, 1), default=0)
    tx.add_argument("--clock", default="internal")
    tx.add_argument("--time-source", default="internal")
    tx.add_argument("--start-time", type=float)
    tx.add_argument("--arm", action="store_true", help="enable RF transmission on a terminated bench")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.spec, args.output)
    elif args.action == "prepare-vector":
        prepare_vector(args.vector, args.output, args.rate, args.amplitude)
    else:
        transmit(args)


if __name__ == "__main__":
    main()
