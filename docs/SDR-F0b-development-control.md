# F0b development control

This branch pins the imported Vivado 2026.2 project and IP configuration.
No FPGA RTL or XDC source changes from the F0a control are included.
The project uses the 2026 Vivado run templates. Clocking Wizard 6.0 is
at revision 20 and both FIFO Generator 13.2 instances are at revision 16.
The build checks the expected revisions and fails if any IP is locked.

## Rebuild from a clean snapshot

From the F0b worktree in the Nix shell:

```fish
set repo "$PWD"
mkdir -p .Xil
set out (mktemp -d .Xil/f0b-control.XXXXXX)
git archive HEAD fpga | tar -x -C "$out"
cd "$out"
env VIVADO_ROOT=$VIVADO_INSTALL     "$repo/scripts/vivado-sandbox" -mode batch     -source "$repo/scripts/rebuild-control-2026.tcl"
```

The batch driver runs the generated synthesis and implementation
scripts through the sandbox's Vivado launcher. It writes the raw image
from the routed checkpoint. Run it in a fresh output directory for
each comparison. Compare the raw `b200.bin` SHA-256 with the historical
2026.2 control in [VERIFY.md](../VERIFY.md).

Use [Stage 0](SDR-Stage-00.md) for board probe and rollback. Record the
FPGA package marking, JTAG IDCODE, FX3 VID/PID and image hash, USB link
speed and UHD startup log before board qualification. Preserve the
verified F0a release image for rollback.

## Offline acceptance

Two clean rebuilds of this source tree both matched the previous
2026.2 raw image byte for byte. SHA-256 for all three images is
`931e1963a048aa915bb33dcee1178d5d03672004ff8d6aaa6947ccfdb49d8d9a`.
The placed I/O report bodies and all parsed implementation metrics
match the historical control. Setup slack is +2.156 ns and hold
slack is +0.036 ns. No setup or hold endpoints failed.

All 25 portable tests passed. Vendor XSim passed the four FIFO
scoreboards and the six assembled DDC/DUC cases. The assembled
trace matches the historical 2026.2 trace byte for byte. The
first rebuild's CDC, timing coverage and bus-skew summaries
match the historical control. The existing exceptions remain.

Both Vivado batches stalled after reporting successful bitstream
generation. They were stopped after the raw images matched and the
separate checkpoint audit completed. The final hashes were unchanged.

## Durable evidence

The archive manifests record SHA-256 for each member. The full Vivado
reports, logs and checkpoints are retained in Git LFS. The existing
[report excerpts](../reports/README.md) give the matching parsed metrics.
The archived image in [VERIFY.md](../VERIFY.md) is the F0b raw image.

| Archive | SHA-256 |
| --- | --- |
| [f0a-release-2024.1.tar.gz](../reports/evidence/f0a-release-2024.1.tar.gz) | `bbedffa94860c00c1792e4695cac1249113308f3afceb26185ac987082dc2ed9` |
| [f0b-historical-2026.2.tar.gz](../reports/evidence/f0b-historical-2026.2.tar.gz) | `8343e4704f58f5986cccef38c28438e32f7cc8eff133a7fe9860f58ba434d816` |
| [f0b-rebuild-first.tar.gz](../reports/evidence/f0b-rebuild-first.tar.gz) | `6409aff814446209ae7a14ff4b7d5c0ffc6ee97a4fc2226775e43c732e4c05a5` |
| [f0b-rebuild-second.tar.gz](../reports/evidence/f0b-rebuild-second.tar.gz) | `5d7161be6ceb6fd8c6a965b7274a0a132f127727000c679da8771a637fa03e54` |
