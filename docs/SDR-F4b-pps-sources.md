# F4b PPS synchronisation and source selection

The FPGA samples onboard PPS (B15), external PPS (G11) and the
registered internal PPS through separate two-stage synchronisers.
UHD's source code values retain their existing meaning. The source
command crosses as a registered one-hot value. The radio domain holds
the current selection if it sees an intermediate zero or multi-hot
word. All mux logic and timekeeper edge detection use the radio clock.

The fixed source applies to both radio timekeepers and the CLK LED.
A valid pulse retains its level until the source falls. Choosing a
source that is already high does not create a timekeeper edge. During a
source change, a pulse already in progress may be truncated or skipped.
The internal generator continues to run at 1 Hz from the 100 MHz bus
clock. Its high phase remains 25%. The registered generator and mux
add a few clock cycles of latency. The `none` setting keeps
the output low.

## Health readback

Extension ABI 1.2 advertises PPS health in capability bit 2. Register
offsets are UHD byte offsets and are identical on both radios.

| Offset | Readback |
| --- | --- |
| 0x28 | Active source code, 0 GNSS, 1 external, 2 internal, 3 none |
| 0x30, 0x38 | GNSS period and age |
| 0x40, 0x48 | External period and age |
| 0x50, 0x58 | Internal period and age |

Each period and age word contains the same 32-bit edge count in its
upper half, followed by the value in radio clocks. The host retries
the pair if an edge falls between the reads. The three input counters
run independently of the source selection. Count wraps at 32 bits.
Period is zero until the second edge. Age starts at the maximum
32-bit unsigned value and saturates when it reaches that value.
The counters reset with the radio domain. Age keeps increasing over a
signal loss and resets at the next observed edge. A period that spans
a radio-clock change or stoppage cannot establish elapsed wall time.

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga f4b.bin \
    --expect-build-id IMAGE_BUILD_ID --pps-health --time-source external
```

## Acceptance and board validation

Require positive setup and hold slack, zero failing endpoints,
unchanged placed I/O and retained FIFO Gray and bus-skew coverage.
Confirm the first-stage PPS exceptions terminate on synchroniser
inputs. Check the CDC report for any new critical crossing and audit
the timekeeper inputs in the radio clock domain.

Exercise active and inactive PPS, reset with a high input, selection
while an input is high, period and age, pulse loss, recovery, and
internal and none modes. Check the register map through the radio
control bench and check the host readback pair consistency.

Use `--time-source` to select and read back a source in the same UHD
device session. Opening a new session can apply UHD's default source.

Verify and load the candidate with an explicit UHD FPGA path. Use
the same FX3 and UHD versions as F4a. On one common instrument
timebase, record the two physical PPS inputs and the selected PPS
output for each source setting. Record the actual input amplitudes
and the effect of disconnecting the MMCX cable. Compare the two UHD
radio channels' last-PPS readbacks. Use the common-reference edge
association and UTC tools in [PLAN.md](../PLAN.md). Record the
instrument-to-UHD edge association independently before comparing
timestamps. Extract and verify the F4a image for rollback.

## Rebuild and audit

Run from the F4b worktree in the Nix shell.

```fish
set repo "$PWD"
set source_commit 62a247acfaefa09e56e0266e8c42b557688bf7e2
mkdir -p .Xil
set build (mktemp -d "$repo/.Xil/f4b.XXXXXX")
set -lx VIVADO_ROOT $VIVADO_INSTALL
git archive "$source_commit" fpga | tar -x -C "$build"
cd "$build"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/rebuild-control-2026.tcl" -tclargs 62a247acfaefa09e
sha256sum b200.bin
set routed "$build/fpga/B210_Project_Firmwire.runs/impl_1/b200_routed.dcp"
for audit in report-f4b-pps report-f3a-crossings report-vendor-cdc
    mkdir "$build/$audit"
    cd "$build/$audit"
    "$repo/scripts/vivado-sandbox" -mode batch -source "$repo/scripts/$audit.tcl" -tclargs "$routed"
end
cd "$repo"
```

Use the [image sidecar](../bitstreams/b210-f4b-vivado-2026.2.md)
to verify the raw image before running the board checks. Use the
[F4a rollback image](../bitstreams/b210-f4a-vivado-2026.2.bin.gz)
for the parent comparison. Follow the F4a wiring and voltage check
before loading either image.
