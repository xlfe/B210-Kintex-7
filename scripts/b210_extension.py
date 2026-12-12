"""Read and configure the B210 Kintex-7 extension through UHD user registers."""

import argparse
import json
import math
from pathlib import Path

from gnss_clock_measure import (
    REFERENCE_CLOCK_CAPABILITY, measure_device_clocks,
)
from offline_measure import fingerprint


MAGIC = 0x4232314B
ABI_MAJOR = 1
IDENTITY_CAPABILITY = 1
RX_PATTERN_CAPABILITY = 2
RX_CIC_CAPABILITY = 32
TX_CIC_CAPABILITY = 64
RX_CORDIC_CAPABILITY = 128
RX_PRESCALE_CAPABILITY = 512
RX_OUTPUT_CAPABILITY = 1024
TX_OUTPUT_CAPABILITY = 2048
CIC_COMPENSATION_CAPABILITY = 4096
WIDEBAND_RX_CAPABILITY = 8192
RX_CIC_MODES = ("vendor", "rne")
TX_CIC_MODES = RX_CIC_MODES
PPS_HEALTH_CAPABILITY = 4
PPS_AUTO_CAPABILITY = 8
ADC_MONITOR_CAPABILITY = 16
PPS_SOURCES = ("gpsdo", "external", "internal", "none")
RX_PATTERNS = ("off", "constant", "impulse", "tone", "prbs")


def read_identity(registers):
    """Read one radio's version, capabilities and published image identifier."""
    header = registers.peek64(8)
    if header >> 32 != MAGIC:
        raise ValueError("No B210 Kintex-7 extension identity on this radio")
    major = (header >> 16) & 0xFFFF
    minor = header & 0xFFFF
    if major != ABI_MAJOR:
        raise ValueError(f"Unsupported extension ABI {major}.{minor}")
    capabilities = registers.peek64(16)
    if not capabilities & IDENTITY_CAPABILITY:
        raise ValueError("Extension did not advertise image identity")
    build_id = registers.peek64(24)
    if not build_id:
        raise ValueError("The image has no assigned build ID")
    return {"abi_major": major, "abi_minor": minor,
            "capabilities": f"{capabilities:016x}", "build_id": f"{build_id:016x}"}


def set_rx_pattern(registers, identity, pattern):
    """Select a pattern on one radio and verify the active mode."""
    if not int(identity["capabilities"], 16) & RX_PATTERN_CAPABILITY:
        raise ValueError("Image does not advertise a receive test pattern")
    mode = RX_PATTERNS.index(pattern)
    registers.poke32(32, mode)
    if registers.peek64(32) != mode:
        raise ValueError("Receive pattern readback does not match the requested mode")


def set_rx_cic_mode(registers, identity, mode):
    """Select a receive CIC reducer while the selected radio is stopped."""
    if not int(identity["capabilities"], 16) & RX_CIC_CAPABILITY:
        raise ValueError("Image does not advertise runtime RX CIC rounding")
    value = RX_CIC_MODES.index(mode)
    registers.poke32(128, value)
    if registers.peek64(128) != value:
        raise ValueError("RX CIC mode readback disagrees. Stop RX before changing mode")


def set_tx_cic_mode(registers, identity, mode):
    """Select a transmit CIC reducer while the selected radio is stopped."""
    if not int(identity["capabilities"], 16) & TX_CIC_CAPABILITY:
        raise ValueError("Image does not advertise runtime TX CIC rounding")
    value = TX_CIC_MODES.index(mode)
    registers.poke32(136, value)
    if registers.peek64(136) != value:
        raise ValueError("TX CIC mode readback disagrees. Stop TX before changing mode")


def set_rx_cordic_mode(registers, identity, mode):
    """Select the CORDIC width reduction while the radio's RX is stopped."""
    if not int(identity["capabilities"], 16) & RX_CORDIC_CAPABILITY:
        raise ValueError("Image does not advertise runtime RX CORDIC rounding")
    value = RX_CIC_MODES.index(mode)
    registers.poke32(144, value)
    if registers.peek64(144) != value:
        raise ValueError("RX CORDIC mode readback disagrees. Stop RX before changing mode")


def set_rx_prescale_mode(registers, identity, mode):
    """Select RX pre-scaler rounding while the radio's RX is stopped."""
    if not int(identity["capabilities"], 16) & RX_PRESCALE_CAPABILITY:
        raise ValueError("Image does not advertise runtime RX pre-scaler rounding")
    value = RX_CIC_MODES.index(mode)
    registers.poke32(168, value)
    if registers.peek64(168) != value:
        raise ValueError("RX pre-scaler mode readback disagrees. Stop RX before changing mode")


def set_rx_output_mode(registers, identity, mode):
    """Select final IQ rounding while the selected radio is stopped."""
    if not int(identity["capabilities"], 16) & RX_OUTPUT_CAPABILITY:
        raise ValueError("Image does not advertise runtime RX output rounding")
    value = RX_CIC_MODES.index(mode)
    registers.poke32(176, value)
    if registers.peek64(176) != value:
        raise ValueError("RX output mode readback disagrees. Stop RX before changing mode")


def set_tx_output_mode(registers, identity, mode):
    """Select final DAC rounding while the selected radio is stopped."""
    if not int(identity["capabilities"], 16) & TX_OUTPUT_CAPABILITY:
        raise ValueError("Image does not advertise runtime TX output rounding")
    value = RX_CIC_MODES.index(mode)
    registers.poke32(184, value)
    if registers.peek64(184) != value:
        raise ValueError("TX output mode readback disagrees. Stop TX before changing mode")


def set_rx_filter(registers, identity, capability, offset, label, enabled):
    if not int(identity["capabilities"], 16) & capability:
        raise ValueError(f"Image does not advertise {label}")
    registers.poke32(offset, int(enabled))
    state = registers.peek64(offset)
    if bool(state & 1) != enabled:
        raise ValueError(f"{label} request disagrees. Stop RX before changing mode")
    return {"requested": enabled, "active": bool(state & 2)}


def set_cic_compensation(registers, identity, enabled):
    """Set the stopped-radio request and return the effective state."""
    return set_rx_filter(registers, identity, CIC_COMPENSATION_CAPABILITY, 192,
                         "CIC compensation", enabled)


def set_wideband_rx(registers, identity, enabled):
    """Set the stopped-radio request and return the effective state."""
    return set_rx_filter(registers, identity, WIDEBAND_RX_CAPABILITY, 200,
                         "wideband RX", enabled)


def read_pps_health(registers, identity):
    """Read a coherent period and age pair for each input in radio clocks."""
    if not int(identity["capabilities"], 16) & PPS_HEALTH_CAPABILITY:
        raise ValueError("Image does not advertise PPS health")
    selected = registers.peek64(40)
    if not 0 <= selected < len(PPS_SOURCES):
        raise ValueError(f"Invalid active PPS source {selected}")

    sources = {}
    for index, name in enumerate(PPS_SOURCES[:3]):
        offset = 48 + 16 * index
        for _ in range(4):
            period = registers.peek64(offset)
            age = registers.peek64(offset + 8)
            if period >> 32 == age >> 32:
                break
        else:
            raise ValueError(f"PPS health changed while reading {name}")
        count = period >> 32
        sources[name] = {
            "edges": count,
            "period_radio_clocks": period & 0xFFFFFFFF or None,
            "age_radio_clocks": age & 0xFFFFFFFF,
        }
    return {"active_source": PPS_SOURCES[selected], "sources": sources}


def read_pps_auto(registers):
    """Read the automatic policy and the two input qualification flags."""
    value = registers.peek64(96)
    return {"enabled": bool(value & 1), "gpsdo_qualified": bool(value & 2),
            "external_qualified": bool(value & 4)}


def set_pps_auto(registers, identity, enable):
    """Set the board-wide automatic policy through radio 0."""
    if not int(identity["capabilities"], 16) & PPS_AUTO_CAPABILITY:
        raise ValueError("Image does not advertise automatic PPS")
    registers.poke32(36, int(enable))
    if read_pps_auto(registers)["enabled"] != enable:
        raise ValueError("Automatic PPS readback does not match the requested mode")


def configure_adc_monitor(registers, command):
    """Set the accumulation state or clear the live ADC epoch."""
    mode = {"off": 0, "on": 1, "clear": 2}[command]
    registers.poke32(104, mode)
    control = registers.peek64(104)
    if (mode < 2 and (control & 1) != mode) or (mode == 2 and control & 2):
        raise ValueError("ADC monitor control readback does not match the request")


def read_adc_snapshot(registers, identity, command=None):
    """Capture a coherent snapshot of the pre-DDC converter counters."""
    if not int(identity["capabilities"], 16) & ADC_MONITOR_CAPABILITY:
        raise ValueError("Image does not advertise ADC telemetry")
    if command is not None:
        configure_adc_monitor(registers, command)
    generation = ((registers.peek64(104) >> 32) + 1) & 0xFFFFFFFF
    registers.poke32(104, 3)
    status = registers.peek64(104)
    clips = registers.peek64(112)
    peaks = registers.peek64(120)
    if status >> 32 != generation or not status & 2 or status != registers.peek64(104):
        raise ValueError("ADC snapshot is missing or changed during readback")

    return {
        "enabled": bool(status & 1),
        "generation": generation,
        "samples": peaks >> 32,
        "sample_count_saturated": bool(status & 64),
        "i": {"peak": peaks & 0xFFF, "rail_count": clips & 0xFFFFFFFF,
              "rail_seen": bool(status & 4), "rail_count_saturated": bool(status & 16)},
        "q": {"peak": (peaks >> 12) & 0xFFF, "rail_count": clips >> 32,
              "rail_seen": bool(status & 8), "rail_count_saturated": bool(status & 32)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--fpga", type=Path, required=True)
    parser.add_argument("--channel", type=int, choices=(0, 1), default=0)
    parser.add_argument("--expect-build-id", help="expected 16-digit hex ID")
    parser.add_argument("--rx-pattern", choices=RX_PATTERNS)
    parser.add_argument("--rx-cic-mode", choices=RX_CIC_MODES)
    parser.add_argument("--tx-cic-mode", choices=TX_CIC_MODES)
    parser.add_argument("--rx-cordic-mode", choices=RX_CIC_MODES)
    parser.add_argument("--rx-prescale-mode", choices=RX_CIC_MODES)
    parser.add_argument("--rx-output-mode", choices=RX_CIC_MODES)
    parser.add_argument("--tx-output-mode", choices=RX_CIC_MODES)
    parser.add_argument("--cic-compensation", choices=("off", "on"))
    parser.add_argument("--wideband-rx", choices=("off", "on"))
    parser.add_argument("--pps-health", action="store_true", help="read PPS source counters")
    parser.add_argument("--time-source", choices=PPS_SOURCES,
                        help="select a UHD time source on this open device before reading PPS")
    parser.add_argument("--pps-auto", choices=("on", "off"), help="change board-wide PPS arbitration")
    parser.add_argument("--adc-telemetry", action="store_true", help="snapshot raw ADC telemetry")
    parser.add_argument("--adc-monitor", choices=("on", "off", "clear"),
                        help="control the selected radio's ADC monitor before snapshotting")
    parser.add_argument("--gnss-clock-intervals", type=int, help="estimate clock error across consecutive PPS intervals")
    parser.add_argument("--gnss-clock-timeout", type=float, default=60)
    parser.add_argument("--pps-edge-bound-ns", type=float, help="known per-edge timing uncertainty in ns")
    args = parser.parse_args()
    if args.wideband_rx is not None and not args.expect_build_id:
        parser.error("--wideband-rx requires --expect-build-id")
    if args.cic_compensation is not None and not args.expect_build_id:
        parser.error("--cic-compensation requires --expect-build-id")
    if args.tx_output_mode is not None and not args.expect_build_id:
        parser.error("--tx-output-mode requires --expect-build-id")
    if args.gnss_clock_intervals is not None:
        if args.gnss_clock_intervals < 2 or not args.expect_build_id:
            parser.error("GNSS clock measurement requires at least two intervals and --expect-build-id")
        if not math.isfinite(args.gnss_clock_timeout) or args.gnss_clock_timeout <= 0:
            parser.error("--gnss-clock-timeout must be finite and positive")
        if not 0 <= (args.pps_edge_bound_ns if args.pps_edge_bound_ns is not None else -1) < 1e9:
            parser.error("supply a known --pps-edge-bound-ns in [0, 1e9)")
    if args.adc_monitor is not None and not args.adc_telemetry:
        parser.error("--adc-monitor requires --adc-telemetry")
    if args.adc_telemetry and not args.expect_build_id:
        parser.error("--adc-telemetry requires --expect-build-id")
    if args.pps_auto is not None and (
        not args.pps_health or not args.expect_build_id or args.channel != 0
    ):
        parser.error("--pps-auto requires --pps-health, --expect-build-id and radio 0")
    if args.pps_auto == "on" and args.time_source is not None:
        parser.error("Select either automatic PPS or a manual time source")
    if args.time_source is not None and (not args.pps_health or not args.expect_build_id):
        parser.error("--time-source requires --pps-health and --expect-build-id")
    if args.rx_pattern is not None and not args.expect_build_id:
        parser.error("--rx-pattern requires --expect-build-id")
    if args.rx_cic_mode is not None and not args.expect_build_id:
        parser.error("--rx-cic-mode requires --expect-build-id")
    if args.tx_cic_mode is not None and not args.expect_build_id:
        parser.error("--tx-cic-mode requires --expect-build-id")
    if args.rx_cordic_mode is not None and not args.expect_build_id:
        parser.error("--rx-cordic-mode requires --expect-build-id")
    if args.rx_prescale_mode is not None and not args.expect_build_id:
        parser.error("--rx-prescale-mode requires --expect-build-id")
    if args.rx_output_mode is not None and not args.expect_build_id:
        parser.error("--rx-output-mode requires --expect-build-id")
    image = args.fpga.resolve()
    if not args.serial or "," in str(image) or "," in args.serial:
        parser.error("Supply a serial and FPGA path without commas")
    expected = args.expect_build_id
    if expected is not None:
        if len(expected) != 16 or any(c not in "0123456789abcdefABCDEF" for c in expected):
            parser.error("--expect-build-id must have 16 hexadecimal digits")
        expected = expected.lower()

    import uhd

    selected_image = fingerprint(image)
    radio = uhd.usrp.MultiUSRP(f"type=b200,serial={args.serial},fpga={image},enable_user_regs")
    registers = radio.get_user_settings_iface(args.channel)
    identity = read_identity(registers)
    if expected is not None and identity["build_id"] != expected:
        raise SystemExit("Running image ID does not match the requested ID")
    if args.rx_pattern is not None:
        set_rx_pattern(registers, identity, args.rx_pattern)
        identity["rx_pattern"] = args.rx_pattern
    if args.rx_cic_mode is not None:
        set_rx_cic_mode(registers, identity, args.rx_cic_mode)
        identity["rx_cic_mode"] = args.rx_cic_mode
    if args.tx_cic_mode is not None:
        set_tx_cic_mode(registers, identity, args.tx_cic_mode)
        identity["tx_cic_mode"] = args.tx_cic_mode
    if args.rx_cordic_mode is not None:
        set_rx_cordic_mode(registers, identity, args.rx_cordic_mode)
        identity["rx_cordic_mode"] = args.rx_cordic_mode
    if args.rx_prescale_mode is not None:
        set_rx_prescale_mode(registers, identity, args.rx_prescale_mode)
        identity["rx_prescale_mode"] = args.rx_prescale_mode
    if args.rx_output_mode is not None:
        set_rx_output_mode(registers, identity, args.rx_output_mode)
        identity["rx_output_mode"] = args.rx_output_mode
    if args.tx_output_mode is not None:
        set_tx_output_mode(registers, identity, args.tx_output_mode)
        identity["tx_output_mode"] = args.tx_output_mode
    if args.cic_compensation is not None:
        identity["cic_compensation"] = set_cic_compensation(
            registers, identity, args.cic_compensation == "on",
        )
    if args.wideband_rx is not None:
        identity["wideband_rx"] = set_wideband_rx(registers, identity, args.wideband_rx == "on")
    if args.pps_auto is not None:
        set_pps_auto(registers, identity, args.pps_auto == "on")
    if args.pps_health:
        if args.time_source is not None:
            if not int(identity["capabilities"], 16) & PPS_HEALTH_CAPABILITY:
                raise SystemExit("Image does not advertise PPS health")
            radio.set_time_source(args.time_source)
        health = read_pps_health(registers, identity)
        if args.time_source is not None and health["active_source"] != args.time_source:
            raise SystemExit("Active PPS source does not match the requested source")
        identity["pps_health"] = health
        if int(identity["capabilities"], 16) & PPS_AUTO_CAPABILITY:
            identity["pps_auto"] = read_pps_auto(registers)
    if args.adc_telemetry:
        identity["adc_telemetry"] = read_adc_snapshot(registers, identity, args.adc_monitor)
    if args.gnss_clock_intervals is not None:
        if not int(identity["capabilities"], 16) & REFERENCE_CLOCK_CAPABILITY:
            raise SystemExit("Image does not advertise GNSS reference clock counts")
        identity["gnss_clock"] = measure_device_clocks(
            registers, radio.get_master_clock_rate(), args.gnss_clock_intervals,
            args.gnss_clock_timeout, args.pps_edge_bound_ns,
        )
    print(json.dumps({**identity, "device_serial": args.serial, "device_channel": args.channel,
                      "selected_fpga": selected_image, "uhd_version": uhd.__version__}, indent=2))


if __name__ == "__main__":
    main()
