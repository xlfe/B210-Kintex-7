#!/usr/bin/env python3
"""Run scheduled T3 sweep legs and build a tracking analysis specification."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import os
import time
from types import SimpleNamespace

from bench_stimulus import prepare, transmit
from capture_iq import capture
from offline_measure import fingerprint, save_json


ROLES = ("through", "dut", "noise")



def open_radios(plan_path, rx, tx, role, tx_rate, *, fx3=None):
    import uhd

    firmware_arg = ""
    if fx3 is not None:
        fx3 = fx3.resolve()
        if "," in str(fx3):
            raise ValueError("FX3 path must not contain commas")
        fingerprint(fx3)
        firmware_arg = f",fw={fx3}"
    radios = []
    for device in (rx,) if role == "noise" else (rx, tx):
        image = (plan_path.parent / device["fpga"]).resolve()
        serial = device["serial"]
        if "," in str(image) or "," in serial:
            raise ValueError("FPGA paths and serials must not contain commas")
        fingerprint(image)
        radio = uhd.usrp.MultiUSRP(f"type=b200,serial={serial},fpga={image}{firmware_arg}")
        radio.set_clock_source("external")
        radio.set_time_source("external")
        radios.append(radio)
    radios[0].set_rx_rate(rx["rate"], 0)
    if len(radios) == 2:
        radios[1].set_tx_rate(tx_rate, 0)

    def last_pps():
        return [radio.get_time_last_pps().get_real_secs() for radio in radios]

    baseline = last_pps()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if all(current != previous for current, previous in zip(last_pps(), baseline)):
            break
        time.sleep(0.01)
    else:
        raise RuntimeError("External PPS did not advance on every board")
    armed_at = time.monotonic()
    for radio in radios:
        radio.set_time_next_pps(uhd.types.TimeSpec(0))
    if time.monotonic() - armed_at > 0.2:
        raise RuntimeError("PPS synchronisation commands took too long")
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if all(tick == 0 for tick in last_pps()):
            time.sleep(0.02)
            if all(tick == 0 for tick in last_pps()):
                return radios
        time.sleep(0.01)
    raise RuntimeError("Boards did not report the requested PPS epoch")


def run_leg(plan_path, output, role, start, spacing, armed):
    if role != "noise" and not armed:
        raise ValueError("TX is disarmed. Pass --arm after setting up the terminated bench")
    if not all(math.isfinite(x) and x > 0 for x in (start, spacing)):
        raise ValueError("Start and spacing must be finite and positive")
    plan_sha = fingerprint(plan_path)["sha256"]
    plan = json.loads(plan_path.read_text())
    rx, tx = plan["rx"], plan["tx"]
    fx3 = plan_path.parent / plan["fx3"] if "fx3" in plan else None
    if rx["serial"] == tx["serial"]:
        raise ValueError("RX and TX must use distinct device serials")
    frequencies = plan["frequencies_hz"]
    if not frequencies or len(set(frequencies)) != len(frequencies):
        raise ValueError("Supply distinct RF frequencies")
    spec_path = plan_path.parent / plan["tone"]
    tone_sha = fingerprint(spec_path)["sha256"]
    tone = json.loads(spec_path.read_text())
    if tone["kind"] != "tone" or len(tone["offsets_hz"]) != 1:
        raise ValueError("Tracking requires a single fixed tone")
    offset = tone["offsets_hz"][0]
    centres = [frequency - offset for frequency in frequencies]
    if any(not 70e6 <= centre <= 6e9 for centre in centres):
        raise ValueError("Requested tuning centres must be in the 70 MHz to 6 GHz range")
    if not 0 < abs(offset) < rx["rate"] / 2:
        raise ValueError("Tone offset must be nonzero and within RX Nyquist")
    lead = plan["tx_lead_seconds"]
    duration = rx["samples"] / rx["rate"]
    tx_duration = tone["sample_count"] / tone["sample_rate_hz"]
    if not 0 < lead or not lead + duration < tx_duration < spacing:
        raise ValueError("RX window must fit inside the TX burst and points must not overlap")

    output.mkdir()
    if role != "noise":
        prepare(spec_path, output / "tone")
    radio_options = {"fx3": fx3} if fx3 is not None else {}
    radios = open_radios(plan_path, rx, tx, role, tone["sample_rate_hz"], **radio_options)
    shared = {"clock": "external", "time_source": "external", "channel": 0, "fx3": fx3}
    entries = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for index, centre in enumerate(centres):
            point = output / f"{index:04d}"
            point.mkdir()
            tx_start = start + index * spacing
            rx_start = tx_start + lead
            rx_args = SimpleNamespace(
                **shared, output=point / "rx", fpga=plan_path.parent / rx["fpga"],
                serial=rx["serial"], stimulus_id=f"tracking-point-{index}",
                samples=rx["samples"], rate=rx["rate"], bandwidth=rx["bandwidth"],
                start_time=rx_start, frequency=centre, gain=rx["gain"], lo_offset=None,
                antenna="RX2", dc_tracking="default", dual_channel=False,
                expect_adc_build_id=None, clock_correction_build_id=None,
            )
            pending = [pool.submit(capture, rx_args, radio=radios[0])]
            if role != "noise":
                tx_args = SimpleNamespace(
                    **shared, output=point / "tx", fpga=plan_path.parent / tx["fpga"],
                    serial=tx["serial"], stimulus=output / "tone", arm=True,
                    frequency=centre, gain=tx["gain"], start_time=tx_start,
                )
                pending.append(pool.submit(transmit, tx_args, radio=radios[1]))
            for job in pending:
                job.result()
            entries.append({
                "iq": str((point / "rx" / "capture.iq").relative_to(output)),
                "metadata": str((point / "rx" / "capture.json").relative_to(output)),
                "tx": str((point / "tx" / "transmit.json").relative_to(output)) if role != "noise" else None,
            })
    save_json(output / "leg.json", {
        "role": role, "plan_sha256": plan_sha,
        "tone_sha256": tone_sha, "tone_offset_hz": offset,
        "points": entries,
    })


def combine(legs, output):
    records = [json.loads((leg / "leg.json").read_text()) for leg in legs]
    if tuple(record["role"] for record in records) != ROLES:
        raise ValueError("Supply through, DUT and noise leg directories in order")
    base = records[0]
    for record in records[1:]:
        for field in ("plan_sha256", "tone_sha256", "tone_offset_hz"):
            if record[field] != base[field]:
                raise ValueError(f"Tracking legs differ in {field}")
        if len(record["points"]) != len(base["points"]):
            raise ValueError("Tracking legs have different point counts")

    runs = []
    for points in zip(*(record["points"] for record in records), strict=True):
        run = {"tone_offset_hz": base["tone_offset_hz"]}
        for role, leg, point in zip(ROLES, legs, points):
            def resolve(key):
                path = leg / point[key]
                if not path.is_file():
                    raise ValueError(f"Missing completed capture input: {path}")
                return os.path.relpath(path, output.parent)

            run[role] = [resolve("iq"), resolve("metadata")]
            if role != "noise":
                run[f"{role}_tx"] = resolve("tx")
        runs.append(run)
    with output.open("x") as report:
        json.dump({"runs": runs}, report, indent=2)
        report.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    leg = actions.add_parser("leg")
    leg.add_argument("role", choices=ROLES)
    leg.add_argument("plan", type=Path)
    leg.add_argument("output", type=Path)
    leg.add_argument("--start", required=True, type=float)
    leg.add_argument("--spacing", required=True, type=float)
    leg.add_argument("--arm", action="store_true")
    join = actions.add_parser("combine")
    join.add_argument("legs", type=Path, nargs=3)
    join.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "leg":
            run_leg(args.plan, args.output, args.role, args.start, args.spacing, args.arm)
        else:
            combine(args.legs, args.output)
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
