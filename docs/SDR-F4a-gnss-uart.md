# F4a receive-only GNSS UART

F4a exposes the module's transmit line to the existing B210 UART
transport. It starts from F3a `479207e`. The expected board input
is `GPS_TXD` from module pin 2 to B14. The schematic shows B14 in
bank 16 with a 3.3 V VCCO. The board XDC uses LVCMOS33.
The image adds an input with a pull-up and a two-stage synchroniser
in the 100 MHz bus clock domain. The module's receive pin is left
unconnected in the design. PPS routing is unchanged until F4b.

The UART receives 38,400-baud 8N1 traffic using 2,604 bus clocks
per bit. UHD still opens the existing stream by sending its first
UART command with SID `0x00000030`. The FPGA then emits received
bytes on `0x00300000`. UHD supplies a transmit divider of 868 for
its 115,200-baud probe. That divider has no effect on GNSS RX.
The FPGA's unconnected UART output cannot send setup commands
to the module.

The GPSDO status at `SR_CORE_GPSDO_ST` resets to zero on bus reset
so UHD attempts detection. UHD can write `0x83` after a failed probe
to suppress another attempt until bus reset.

## Stock UHD detection

The stock UHD 4.9 and 4.11 B2xx driver probes the UART on B210-class
products when the status permits it. Generic detection in the reviewed
`gps_ctrl.cpp` looks for a line starting with `$GP`. UHD 4.9
uses a 650 ms detection window and 4.11 uses 1,000 ms. A receive-only
module does not answer `*IDN?`. A module that emits only `$GN`
sentences therefore remains invisible to stock generic detection.
A module that emits `$GP` at sparse intervals may miss the window. Watch for complete `$GP`
GGA and RMC lines during startup. The FPGA preserves both talker IDs
and their checksums. The fitted module's configuration remains to
be measured.

The portable test exercises the actual FPGA synchroniser, UART,
command FIFO and CHDR formatter. It sends the UHD UART commands
with their host divider, injects timed `$GP` and `$GN` lines and
checks the returned bytes, packet fields and status readback. It
checks the stock detection condition on those bytes. USB, the
running UHD probe and the fitted module are covered by the board test.

## Acceptance and first board check

Require positive routed setup and hold slack, zero failing endpoints
and no new unexplained critical CDC paths. The scope of the placed I/O
difference is the B14 input. Confirm the false path ends at its first
synchroniser stage, and verify the original FIFO timing and the
bus-skew coverage. Rerun the portable and XSim regressions.

Before selecting the candidate image, verify the module transmit pin
reaches B14 and measure its idle level and the relevant bank supply.
Consult the board schematic and measure with a high-impedance probe.
Do not select the candidate until the wiring and voltage fit that
input configuration. Record the measured baud rate, talker IDs, message
types, checksum validity and timing between complete `$GP` lines.

Probe stock UHD with the F4a image and the same FX3 and board settings
as F3a. Save the startup log and query the `gps_*` motherboard
sensors. Confirm `gpsdo` can be selected as the time source. PPS source
qualification belongs to F4b. Reopen after a fresh bus reset and test
repeatability. If the probe fails, keep the serial trace and verify
the expected detection window before changing firmware. Roll back to
the verified F3a image for other experiments.

## Replay the FPGA bytes through UHD

The integration test writes the recovered UART bytes to `gnss.uart`.
The replay compiles the GPS controller translation unit from each UHD
release tag with a mock UART and the installed UHD 4.9 utility library.
It exercises the released detection and sensor code. End-to-end USB
and the full UHD 4.11 host stack have separate qualification checks.

Set `uhd_source` to the checkout containing both UHD tags.
Set `uhd_include` and `boost_include` to the installed header
directories containing `uhd/config.hpp` and `boost/algorithm/string.hpp`.

```fish
mkdir -p .Xil
set out (mktemp -d "$PWD/.Xil/f4a-gnss-sim.XXXXXX")
pytest -q tests/test_b210_gnss.py --basetemp "$out/rtl"
python3 scripts/check_uhd_gnss.py \
    "$out/rtl/test_gnss_uart_preserves_nmea_0/gnss.uart" "$out/uhd" \
    --uhd-source "$uhd_source" --uhd-include "$uhd_include" \
    --boost-include "$boost_include"
```

## Rebuild and audit

Run from the F4a worktree in the Nix shell.

```fish
set repo "$PWD"
set source_commit c13f03b2a6e4dce555268600376a4304329d2457
mkdir -p .Xil
set build (mktemp -d "$repo/.Xil/f4a.XXXXXX")
set -lx VIVADO_ROOT $VIVADO_INSTALL
git archive "$source_commit" fpga | tar -x -C "$build"
cd "$build"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/rebuild-control-2026.tcl" -tclargs c13f03b2a6e4dce5
sha256sum b200.bin
set routed "$build/fpga/B210_Project_Firmwire.runs/impl_1/b200_routed.dcp"
mkdir "$build/gnss-audit" "$build/gray-audit" "$build/cdc-audit"
cd "$build/gnss-audit"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/report-f4a-gnss.tcl" -tclargs "$routed"
cd "$build/gray-audit"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/report-f3a-crossings.tcl" -tclargs "$routed"
cd "$build/cdc-audit"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/report-vendor-cdc.tcl" -tclargs "$routed"
cd "$repo"
```

After verifying the pin and voltage, decompress the F4a image and
confirm its SHA-256 against its sidecar. Use the same device serial,
FX3 firmware and settings as F3a.

```fish
gzip -dc bitstreams/b210-f4a-vivado-2026.2.bin.gz > f4a.bin
sha256sum f4a.bin
uhd_usrp_probe --args "type=b200,serial=BOARD_SERIAL,fpga=$PWD/f4a.bin"
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga f4a.bin \
    --expect-build-id c13f03b2a6e4dce5
```

Repeat the probe with the extracted F3a image to roll back, and
expect build ID `a0a589a267f320a1`.
