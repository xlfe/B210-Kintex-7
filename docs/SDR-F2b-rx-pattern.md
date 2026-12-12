# F2b pre-DDC receive test patterns

The pattern selector replaces the sample word at the DDC input on the
selected radio. It uses the radio clock and runs independently of USB
or the receive streamer. Mode zero passes the existing ADC or TX
loopback word through without a register or a cycle of added latency.
Both radios reset to mode zero. Transmit controls are unaffected.

ABI 1.1 advertises receive test patterns in capability bit 1. Write
the full 32-bit mode value with `poke32(0x20, mode)` and read it back
with `peek64(0x20)`. Values above 4 are ignored. An accepted write,
including a repeat of the current mode, restarts the generator.

| Mode | Input samples in signed 16-bit I/Q |
| ---: | --- |
| 0 | Existing sample word |
| 1 | Constant `(+16384, -8192)` |
| 2 | One `(+16384, 0)` radio-clock sample, followed by zeros |
| 3 | Fs/4 complex tone at amplitude 16384, starting on positive I and advancing towards positive Q |
| 4 | 32-bit LFSR seeded with 1, shifting left with feedback from bits 31, 21, 1 and 0. I uses bits 31–20 and Q uses bits 15–4, both zero-extended. |

The first sample appears at the mux after the mode write takes effect.
For impulse latency or a phase-aligned capture, keep streaming and
configure the pattern through the same open UHD device. Schedule the
control write where supported and verify its application time on the
board. A CLI invocation is suitable for register inspection and
continuous patterns. It can finish after a one-shot pulse has passed.

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga f2b.bin \
    --channel 0 --expect-build-id IMAGE_BUILD_ID --rx-pattern tone
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga f2b.bin \
    --channel 0 --expect-build-id IMAGE_BUILD_ID --rx-pattern off
```

## Offline acceptance and hardware validation

Require positive routed setup and hold slack with zero failing
endpoints. Compare the I/O report, constraint coverage and critical CDC
records with F2a. No new unexplained critical crossing or unconstrained
endpoint is allowed. Use a budget of 300 extra slice LUTs for both
generators together, with no additional BRAM or DSP use. Retain the
full checkpoint and reports.

Send writes through the real radio control processor in the portable
bench. Check the ABI and readback, invalid writes, one-shot length,
radio isolation and zero-latency bypass for ADC and loopback. Check the
tone phase and PRBS restart against fixed vectors. The DSP XSim tests
exercise the vendor DDC and DUC separately. On hardware, compare both
radios with the F2a parent in mode zero, then capture each pattern at a
fixed sample rate, decimation and halfband setting. Compare the stream
with a simulation at those settings and measure latency from an impulse
with a known trigger time.

## Assembled DDC simulation

Run the pattern test with the functional netlist from the vendor chain
test. The runner feeds the same netlist in separate runs with the
actual injector and independently generated input samples. This lets
the test run within the XSim Basic instance limit.

```fish
set sim (mktemp -d .Xil/f2b-sim.XXXXXX)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_vendor_chains.py "$sim/vendor"
python3 scripts/check_rx_pattern_chains.py "$sim/vendor/vendor_chains_netlist.v" "$sim/pattern"
```

The bench compares 512 output samples per mode at R1 with both
halfbands bypassed and the mixer set to zero. With these settings the
impulse produces one nonzero output 38 radio clocks after it first
appears at the DDC input. Timestamp alignment across USB still needs
board validation.

## Rebuild, load and roll back

Run from this worktree in the Nix shell.

```fish
set repo "$PWD"
set source_commit 4f0a2434abb7386a20df64c052c3c0a5ceef6ddb
mkdir -p .Xil
set build (mktemp -d "$repo/.Xil/f2b-build.XXXXXX")
git archive "$source_commit" fpga | tar -x -C "$build"
cd "$build"
env VIVADO_ROOT=$VIVADO_INSTALL \
    "$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/rebuild-control-2026.tcl" -tclargs 4f0a2434abb7386a
sha256sum b200.bin
cd "$repo"
```

To use the archived image, decompress it and compare the resulting
SHA-256 with the [sidecar](../bitstreams/b210-f2b-vivado-2026.2.md).
Substitute the board serial and use the same FX3 image and settings as
F2a. The FPGA image path tells UHD which image to load into the FPGA
during probe.

```fish
gzip -dc bitstreams/b210-f2b-vivado-2026.2.bin.gz > f2b.bin
sha256sum f2b.bin
uhd_usrp_probe --args "type=b200,serial=BOARD_SERIAL,fpga=$PWD/f2b.bin"
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga f2b.bin \
    --expect-build-id 4f0a2434abb7386a
```

For rollback, extract and verify `b210-f2a-vivado-2026.2.bin.gz` using
the F2a sidecar. Repeat the probe with that path and expect build ID
`199e05675f7b2d12`. Repeat the baseline probe and capture before
qualifying another image.
