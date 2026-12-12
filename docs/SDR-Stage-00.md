# Stage 0 control images

Stage 0 preserves the existing FPGA artefacts and records their offline
verification. Read [VERIFY.md](../VERIFY.md) for the build and IP versions,
and [PLAN.md](../PLAN.md) for the simulator and checkpoint commands.

| Control | Raw SHA-256 | Routed setup / hold slack |
| --- | --- | --- |
| v1.0 Vivado 2024.1 | `bb15146d62603a99343086a0ad9a9cd02a7f593e51ee760ca8b0bfeeeaa206bf` | +2.299 ns / +0.032 ns |
| v1.0 Vivado 2026.2 | `931e1963a048aa915bb33dcee1178d5d03672004ff8d6aaa6947ccfdb49d8d9a` | +2.156 ns / +0.036 ns |

The published ZIP passed its checksum. The extracted release and the
archived 2024.1 control match the saved 2024.1 implementation binary
byte for byte. The archived 2026.2 control matches its saved binary
byte for byte. This verification reused the saved implementation runs.
The 2026.2 build used upgraded Clocking Wizard and FIFO Generator
revisions, with the FPGA source exported from the same v1.0 commit.

The portable suite ran in this worktree and passed all 25 tests. The
saved assembled DDC/DUC simulation traces and measurements match
across toolchains. Each saved vendor FIFO run has four passing cases.
Both routed audits include CDC and unconstrained timing coverage.
Known exception and CDC findings remain part of the baseline.

Local verification outputs are under `.Xil/stage-00.u3CX86/` in the
original project checkout. The tracked timing excerpts are under
[reports](../reports/README.md).

## Board acceptance pending

Probe and stream with UHD 4.9.0.0 and the 2024.1 image first. Repeat
with the 2026.2 image using the same board, FX3 image and settings.
Use the explicit `fpga=` image path. Verify tuning readback, RX and TX
streaming and timed operations. Roll back by reopening the device with
the verified 2024.1 image, following the same probe and RX checks.
