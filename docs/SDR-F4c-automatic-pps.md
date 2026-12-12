# F4c automatic PPS arbitration

Automatic PPS is an opt-in board-wide policy. Manual UHD source
selection is the reset default. Disabling automatic PPS restores the
latest manual selection. The reference clock and PPS selection are
separate controls.

The FPGA uses the internal 1 Hz generator measured in radio clocks
as the interval reference. After the reference is available, each
external input needs two successive periods within one-eighth of that
reference to qualify. An out-of-range period or an age greater than
one and a half reference periods clears qualification. GNSS takes
priority when qualified. Otherwise a qualified MMCX input is used.
With neither input qualified, the selected source is `none`.

A source change cannot create a PPS from an input already high.
Automatic mode checks the incoming interval before forwarding an edge
and enforces at least three-quarters of a reference period between
output rises. During handoff, the FPGA can skip a pulse or shorten an
old pulse. Expect a phase step if the sources differ. Capture the actual
edges and associate them independently with UHD time. PPS arbitration
does not synchronise the phase or set UTC. A radio clock-rate change
can invalidate measured periods until the clocks settle and the
sources qualify again.

## Extension ABI 1.3

Capability bit 3 advertises automatic selection. Write 0 (manual) or
1 (automatic) to UHD byte offset `0x24` through radio 0. Both radios
read `0x60`: bit 0 indicates automatic mode, bit 1 GNSS qualification,
and bit 2 external qualification. The F4b active source and health
registers remain available.

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga f4c.bin \
    --expect-build-id IMAGE_BUILD_ID --pps-health --pps-auto on
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga f4c.bin \
    --expect-build-id IMAGE_BUILD_ID --pps-health --pps-auto off --time-source external
```

## Acceptance and board validation

Require positive setup and hold slack with zero failing endpoints,
identical placed I/O and retained F4b PPS and FIFO CDC coverage.
Investigate any new critical crossing or unexplained ignored
constraint. Test minimal output spacing, held-high transitions,
qualification delay, coincident and offset inputs, losses and
recovery from both inputs, and a return to manual mode.

With the boards available, use the same UHD and FX3 settings as the
F4b test. Verify the candidate ID and enable arbitration. Capture both
inputs and the output on the same instrument. Repeat with the GNSS
signal lost and then recovered while external PPS remains present.
Use the [common-reference and UTC analysis in PLAN.md](../PLAN.md)
with independently associated physical and UHD edges. Roll back to
the verified F4b image if the device emits extra edges or does not
follow the selected healthy source.

Stock UHD reports its requested time source. Use the extension's
`active_source` to identify the FPGA's current choice in automatic
mode. An automatic-mode write stays active until explicitly cleared
or until radio reset.

## Offline trace replay

The PPS fixture writes simulated edge times and observed timekeeper
ticks for both input sources. The test pairs input and output on one
timebase and replays synthetic UTC observations from that model.
Its 25 ns input-to-output offset is specific to the test clock and
phase.

```fish
mkdir -p .Xil
set sim (mktemp -d "$PWD/.Xil/f4c-sim.XXXXXX")
pytest -q tests/test_b210_pps.py --basetemp "$sim/pytest"
```

## Rebuild and audit

Run from this worktree in the Nix shell.

```fish
set repo "$PWD"
set source_commit 31350e404f2eddb63cfb82a544c15f52be12da86
mkdir -p .Xil
set build (mktemp -d "$repo/.Xil/f4c.XXXXXX")
set -lx VIVADO_ROOT $VIVADO_INSTALL
git archive "$source_commit" fpga | tar -x -C "$build"
cd "$build"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/rebuild-control-2026.tcl" -tclargs 31350e404f2eddb6
sha256sum b200.bin
set routed "$build/fpga/B210_Project_Firmwire.runs/impl_1/b200_routed.dcp"
for audit in report-f4b-pps report-f3a-crossings report-vendor-cdc
    mkdir "$build/$audit"
    cd "$build/$audit"
    "$repo/scripts/vivado-sandbox" -mode batch -source "$repo/scripts/$audit.tcl" -tclargs "$routed"
end
cd "$repo"
```

Verify the candidate hash using the
[image sidecar](../bitstreams/b210-f4c-vivado-2026.2.md).
The [F4b image](../bitstreams/b210-f4b-vivado-2026.2.bin.gz)
remains available for rollback. Follow F4a's pin and voltage checks
before selecting either image on a board.
