#!/usr/bin/env python3
"""Run and record the B210 Kintex-7 board self-test."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

from b210_extension import PPS_HEALTH_CAPABILITY, read_identity, read_pps_health
from gnss_clock_measure import REFERENCE_CLOCK_CAPABILITY, measure_device_clocks
from offline_measure import fingerprint, save_json


def check(status, **details):
    return {"status": status, **details}


def probe(uhd, args):
    result = {
        "uhd_version": uhd.__version__,
        "device_open": check("not-run"),
        "identity": check("not-run"),
        "gnss": check("not-run"),
        "clock": check("not-run"),
    }
    image = args.fpga.resolve()
    release_control = getattr(args, "release_control", False)
    device_args = f"type=b200,serial={args.serial},fpga={image}"
    if not release_control:
        device_args += ",enable_user_regs"
    fx3 = getattr(args, "fx3", None)
    if fx3 is not None:
        device_args += f",fw={fx3.resolve()}"
    try:
        radio = uhd.usrp.MultiUSRP(device_args)
    except (RuntimeError, ValueError, OSError) as exc:
        result["device_open"] = check("fail", error=str(exc))
        return result
    result["device_open"] = check("pass")
    if release_control:
        for name in ("identity", "gnss", "clock"):
            result[name] = check("not-applicable", reason="release control mode")
        return result

    try:
        registers = radio.get_user_settings_iface(0)
        identity = read_identity(registers)
        other = read_identity(radio.get_user_settings_iface(1))
        status = "pass" if identity == other and identity["build_id"] == args.expect_build_id else "fail"
        result["identity"] = check(status, radio_0=identity, radio_1=other,
                                   expected_build_id=args.expect_build_id)
    except (RuntimeError, ValueError, OSError) as exc:
        result["identity"] = check("fail", error=str(exc))
        return result
    if result["identity"]["status"] != "pass":
        return result

    caps = int(identity["capabilities"], 16)
    try:
        names = radio.get_mboard_sensor_names(0)
        locked = radio.get_mboard_sensor("gps_locked", 0).to_bool() if "gps_locked" in names else None
        health = read_pps_health(registers, identity) if caps & PPS_HEALTH_CAPABILITY else None
        status = "not-run" if locked is None else ("pass" if locked else "fail")
        result["gnss"] = check(status, gps_locked=locked, sensors=names, pps_health=health)
    except (RuntimeError, ValueError, OSError) as exc:
        result["gnss"] = check("fail", error=str(exc))

    if not caps & REFERENCE_CLOCK_CAPABILITY:
        result["clock"] = check("not-run", reason="image has no reference clock counters")
    else:
        try:
            measurement = measure_device_clocks(registers, radio.get_master_clock_rate(),
                                                args.intervals, args.clock_timeout,
                                                args.pps_edge_bound_ns)
            estimates = measurement["estimates"]
            result["clock"] = check("pass" if estimates is not None else "fail",
                                    measurement=measurement)
        except (RuntimeError, ValueError, OSError) as exc:
            result["clock"] = check("fail", error=str(exc))
    return result


def assess_loopback(log, name, expected=2):
    passed = log.count(f"{name} loopback test passed")
    failed = log.count(f"{name} loopback test failed")
    status = "fail" if failed else ("pass" if passed == expected else "not-run")
    return check(status, pass_records=passed, failure_records=failed, expected_records=expected)


def summarise(result, log, output):
    result["codec_loopback"] = assess_loopback(log, "CODEC")
    result["register_loopback"] = assess_loopback(log, "Register")
    statuses = [value["status"] for value in result.values()
                if isinstance(value, dict) and "status" in value]
    result["status"] = ("fail" if "fail" in statuses else
                        "incomplete" if "not-run" in statuses else "pass")
    save_json(output, result)
    return {"pass": 0, "fail": 1, "incomplete": 2}[result["status"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New self-test directory")
    parser.add_argument("--fpga", type=Path, required=True)
    parser.add_argument("--fx3", type=Path, help="explicit B2xx FX3 firmware image")
    parser.add_argument("--serial", required=True)
    image_mode = parser.add_mutually_exclusive_group(required=True)
    image_mode.add_argument("--expect-build-id")
    image_mode.add_argument("--release-control", action="store_true",
                            help="check stock UHD startup loopbacks without extension registers")
    parser.add_argument("--expect-image-sha256", required=True)
    parser.add_argument("--pps-edge-bound-ns", type=float)
    parser.add_argument("--intervals", type=int, default=3)
    parser.add_argument("--clock-timeout", type=float, default=15)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if ((args.expect_build_id is not None and not re.fullmatch("[0-9a-f]{16}", args.expect_build_id))
            or not re.fullmatch("[0-9a-f]{64}", args.expect_image_sha256)):
        parser.error("Supply lowercase build ID and raw SHA-256")
    if not args.release_control and (
        args.pps_edge_bound_ns is None or not 0 <= args.pps_edge_bound_ns < 1e9
    ):
        parser.error("Supply a valid PPS edge bound for a stage image")
    fx3_path = args.fx3.resolve() if args.fx3 is not None else None
    if (not args.serial or any("," in str(value) for value in (args.serial, args.fpga.resolve(), fx3_path))
            or args.intervals < 2
            or not math.isfinite(args.clock_timeout) or args.clock_timeout <= 0):
        parser.error("Invalid serial, FPGA or FX3 path, or GNSS clock measurement settings")

    image = fingerprint(args.fpga)
    if image["sha256"] != args.expect_image_sha256:
        parser.error("Raw FPGA image does not match the expected SHA-256")
    fx3 = fingerprint(fx3_path) if fx3_path is not None else None
    if args.worker:
        import uhd

        save_json(args.output / "probe.json", probe(uhd, args))
        return 0

    args.output.mkdir()
    log_file = args.output.resolve() / "uhd.log"
    env = dict(os.environ, UHD_LOG_LEVEL="debug", UHD_LOG_FILE_LEVEL="debug",
               UHD_LOG_FILE=str(log_file))
    probe_path = args.output / "probe.json"
    with (args.output / "worker.log").open("w") as console:
        try:
            worker = subprocess.run([sys.executable, str(Path(__file__).resolve()), *sys.argv[1:], "--worker"],
                                    env=env, stdout=console, stderr=subprocess.STDOUT,
                                    timeout=60 + args.clock_timeout)
            worker_error = f"Self-test worker exited {worker.returncode}" if worker.returncode else None
        except subprocess.TimeoutExpired:
            worker_error = "Self-test worker timed out"
    if worker_error or not probe_path.exists():
        result = {
            "device_open": check("fail", error=worker_error or "Worker did not write a result"),
            **{name: check("not-run") for name in ("identity", "gnss", "clock")},
        }
    else:
        result = json.loads(probe_path.read_text())
    result.update(serial=args.serial, fpga=image, release_control=args.release_control)
    if fx3 is not None:
        result["fx3_requested"] = fx3
    log = log_file.read_text(errors="replace") if log_file.is_file() else ""
    return summarise(result, log, args.output / "self-test.json")


if __name__ == "__main__":
    raise SystemExit(main())
