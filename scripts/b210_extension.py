"""Read and configure the B210 Kintex-7 extension through UHD user registers."""

import argparse
import json
from pathlib import Path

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
    args = parser.parse_args()
    if args.wideband_rx is not None and not args.expect_build_id:
        parser.error("--wideband-rx requires --expect-build-id")
    if args.cic_compensation is not None and not args.expect_build_id:
        parser.error("--cic-compensation requires --expect-build-id")
    if args.tx_output_mode is not None and not args.expect_build_id:
        parser.error("--tx-output-mode requires --expect-build-id")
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
    print(json.dumps({**identity, "device_serial": args.serial, "device_channel": args.channel,
                      "selected_fpga": selected_image, "uhd_version": uhd.__version__}, indent=2))


if __name__ == "__main__":
    main()
