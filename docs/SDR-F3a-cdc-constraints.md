# F3a bus and radio clock constraints

F2b declares four false paths between the 100 MHz bus clock and the two
radio clock modes. Those false paths override 20 FIFO Generator
max-delay exceptions. The bus-skew checks already operate independently
of those max-delay exceptions.

F3a removes the four clock-level exceptions. FIFO Generator continues
to constrain the Gray pointers through its own scoped XDC. The top
level keeps first-stage exceptions on the listed reset, time-sync and
MIMO synchronisers. It also preserves the existing PPS and front-end
mode waivers at the affected data pins. Those waivers do not establish
CDC correctness. The PPS logic is reviewed in F4 and the front-end
mode CDC remains an inherited finding. The two mutually exclusive
radio-clock inputs retain their clock-group constraint.

Removing the false paths on the F2b linked netlist exposed 26
non-Gray bus-to-radio endpoints and six radio-to-bus endpoints in
each radio mode. The scoped candidate retains those exceptions.
Each of the four directed clock pairs then has 66 Gray-pointer
endpoints with finite setup requirements. The linked-design probe
confirmed all 20 datapath exceptions have coverage.

## Gates

- The routed design must meet setup, hold, and all 20 bus-skew checks.
- All 20 FIFO datapath exceptions must have coverage. Each directed
  clock pair must contain 66 matching Gray-pointer endpoints with
  nonnegative slack at the existing source-clock max-delay limit.
- The scoped waivers must leave no additional unconstrained endpoints
  or unexplained critical CDC findings relative to F2b.
- The placed I/O report must match F2b. No FIFO or datapath RTL
  changes are needed for this stage.

Run the standard routed audit and the crossing gate in separate empty
output directories using Vivado 2026.2. Pass the absolute routed
checkpoint path after `-tclargs` to
`scripts/report-f3a-crossings.tcl`. Retain the generated endpoint table
with the full reports. Rerun the portable, XSim FIFO and assembled DSP
checks before accepting the candidate.

For board qualification, use the same UHD, FX3 and settings as F2b.
Verify the F3a image ID and compare sustained dual-channel reception,
timed starts and restarts with both radio-clock modes. Roll back to
the F2b image if the stage causes sequence errors, bursts at incorrect
timestamps or unexpected overruns.

## Rebuild and audit

Run from the F3a worktree in the Nix shell.

```fish
set repo "$PWD"
set source_commit a0a589a267f320a1b3917fbc9311cb1b9efd0592
mkdir -p .Xil
set build (mktemp -d "$repo/.Xil/f3a-build.XXXXXX")
set -lx VIVADO_ROOT $VIVADO_INSTALL
git archive "$source_commit" fpga | tar -x -C "$build"
cd "$build"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/rebuild-control-2026.tcl" -tclargs a0a589a267f320a1
sha256sum b200.bin
set routed "$build/fpga/B210_Project_Firmwire.runs/impl_1/b200_routed.dcp"
mkdir "$build/gray-audit" "$build/cdc-audit"
cd "$build/gray-audit"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/report-f3a-crossings.tcl" -tclargs "$routed"
cd "$build/cdc-audit"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/report-vendor-cdc.tcl" -tclargs "$routed"
cd "$repo"
```

Use an explicit image path and confirm the build ID before comparing
captures from the two stages. Follow the
[F2b load and probe procedure](SDR-F2b-rx-pattern.md#rebuild-load-and-roll-back)
with build ID `a0a589a267f320a1`. To roll back use the F2b image and
expect build ID `4f0a2434abb7386a`.
