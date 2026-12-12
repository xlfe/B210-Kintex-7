"""Read and configure the B210 Kintex-7 extension through UHD user registers."""

import argparse
import json
from pathlib import Path

from offline_measure import fingerprint


MAGIC = 0x4232314B
ABI_MAJOR = 1
IDENTITY_CAPABILITY = 1
RX_PATTERN_CAPABILITY = 2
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--fpga", type=Path, required=True)
    parser.add_argument("--channel", type=int, choices=(0, 1), default=0)
    parser.add_argument("--expect-build-id", help="expected 16-digit hex ID")
    parser.add_argument("--rx-pattern", choices=RX_PATTERNS)
    args = parser.parse_args()
    if args.rx_pattern is not None and not args.expect_build_id:
        parser.error("--rx-pattern requires --expect-build-id")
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
    print(json.dumps({**identity, "device_serial": args.serial, "device_channel": args.channel,
                      "selected_fpga": selected_image, "uhd_version": uhd.__version__}, indent=2))


if __name__ == "__main__":
    main()
