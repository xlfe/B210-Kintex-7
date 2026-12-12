"""Feed valid 38,400-baud GNSS bytes through the vendor UART and CHDR path."""

from pathlib import Path
import re
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
RTL = next((ROOT / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire"))
SENTENCE_BODY = b"GGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,"


def nmea_sentence(talker):
    payload = talker + SENTENCE_BODY
    checksum = 0
    for byte in payload:
        checksum ^= byte
    return b"$" + payload + f"*{checksum:02X}\r\n".encode()


@pytest.mark.parametrize("alias", [0, 1])
def test_gnss_uart_with_uhd_tx_divider(tmp_path, alias):
    sources = [
        "top/b200/b200_core.v", "lib/control_200/cvita_uart.v",
        "lib/vita_200/context_packet_gen.v", "lib/control/setting_reg.v",
        "lib/control/synchronizer.v", "lib/control/synchronizer_impl.v",
        "lib/control/ram_2port.v", "lib/fifo/axi_fifo.v",
        "lib/fifo/axi_fifo_short.v", "lib/fifo/axi_fifo_bram.v",
        "lib/wishbone/simple_uart_rx.v", "lib/wishbone/simple_uart_tx.v",
    ]
    image = tmp_path / "gnss"
    subprocess.run([
        "iverilog", "-g2012", "-i", "-I", RTL / "lib/control", "-s", "b210_gnss_tb",
        f"-Pb210_gnss_tb.GPS_NMEA_GP_ALIAS={alias}", "-o", image,
        ROOT / "tests/rtl/b210_gnss_tb.sv", *(RTL / path for path in sources),
    ], check=True)
    sim = subprocess.run(["vvp", image], check=True, capture_output=True, text=True, timeout=180)
    assert "B210_GNSS_PASS" in sim.stdout
    uart_bytes = bytes.fromhex(" ".join(re.findall(r"^UART_BYTE ([0-9a-f]{2})$", sim.stdout, re.M)))
    (tmp_path / "gnss.uart").write_bytes(uart_bytes)
    gp, gn = uart_bytes.splitlines(keepends=True)
    assert gp == nmea_sentence(b"GP")
    assert gn == nmea_sentence(b"GP" if alias else b"GN")
    # The pinned stock UHD gps_ctrl.cpp uses this prefix to classify a
    # generic NMEA receiver during initial detection.
    assert gp.startswith(b"$GP")
    assert gn.startswith(b"$GP") == bool(alias)


def test_alias_scope_and_backpressure(tmp_path):
    def line(payload, ending=b"\r\n"):
        checksum = 0
        for byte in payload:
            checksum ^= byte
        return b"$" + payload + f"*{checksum:02X}".encode() + ending

    gga = b"GNGGA,1,2,3"
    rmc = b"GNRMC,123456,A"
    unchanged = [
        line(b"GPGGA,1,2,3"),
        line(b"GNGSA,A,3"),
        line(b"GPGSV,1,1,01"),
        b"$GNGGA,broken*GG\r\n",
        b"$GNRMC,broken*00\r\n",
        line(b"GNGGA," + b"1" * 180),
        b"partial startup data\r\n",
    ]
    raw = b"".join(unchanged + [line(gga), line(rmc, b"\n"), line(gga)])
    expected = b"".join(unchanged + [
        line(b"GP" + gga[2:]), line(b"GP" + rmc[2:], b"\n"), line(b"GP" + gga[2:]),
    ])
    (tmp_path / "input.hex").write_text("".join(f"{byte:02x}\n" for byte in raw))
    subprocess.run([
        "iverilog", "-g2012", "-s", "nmea_gp_alias_tb", "-o", tmp_path / "alias",
        ROOT / "tests/rtl/nmea_gp_alias_tb.sv", RTL / "lib/control_200/cvita_uart.v",
    ], check=True)
    sim = subprocess.run(["vvp", "./alias", f"+count={len(raw)}"], cwd=tmp_path,
                         check=True, capture_output=True, text=True, timeout=10)
    actual = bytes.fromhex(" ".join(re.findall(r"^UART_BYTE ([0-9a-f]{2})$", sim.stdout, re.M)))
    assert actual == expected
