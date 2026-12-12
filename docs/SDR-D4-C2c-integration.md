# D4 DSP and C2c receiver integration

The integration source commit is `b68b2601a36686c8621ef101f18294426d8b72bc`.
It merges the D4 + C1b evidence commit `cf93098` and the C2c host
stack at `03f2c5b`. The C2c hardware parent image is archived at
`d6068b6`. The two parent images are the references for qualification.

The radio user-register interface advertises the combined features
as ABI 1.15. The D4 DSP controls apply to the stock radio path.
The C2a spectrum and C2c receivers still tap ADC data before that
path. Both parents use the same FPGA constraints and IP configuration.
The merged project retains all source entries from both.

## Rebuild

Run from the integration worktree with Vivado 2026.2 available.

```fish
set repo "$PWD"
set build (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
git archive b68b2601a36686c8621ef101f18294426d8b72bc fpga | tar -x -C "$build"
cd "$build"
"$repo/scripts/vivado-sandbox" -mode batch -source "$repo/scripts/rebuild-control-2026.tcl" -tclargs b68b2601a36686c8
sha256sum b200.bin
cd "$repo"
```

## Combined offline checks

All 216 portable tests passed. XSim passed the mixed GPIF packet
comparison, the C2c complete-block FIFO check, four vendor FIFO
scoreboards, and ADC and reference clock readbacks. The assembled
DDC/DUC trace, wideband sweep and CIC compensation response match
D4 + C1b byte for byte. The finite packet tests measured the same
five-clock CIC compensation and seven-clock wideband pipeline
delays as the parent.

## Hardware qualification

Qualify the D4 + C1b and C2c parents separately before testing the
integration. Repeat the stock pattern and full-rate DSP checks
from [D4 + C1b](SDR-D4-C1b-integration.md). Then run the
[C2c procedure](SDR-C2c-narrowband.md) against the combined image,
first with stock DSP settings and then with the intended DSP
changes enabled. Compare stock IQ and timestamps to the D4 parent,
and C2a reports, C2c channel data and drop counters to the C2c parent.

Use the same UHD version, FX3 firmware, RF connection and receiver
settings for each comparison. Keep both rollback images in the
session. If coexistence fails, reload the qualified parent for
the path being checked and preserve the failed capture and logs.
