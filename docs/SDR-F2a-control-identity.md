# F2a extension identity

The FPGA exposes a read-only identity from each radio through the existing
UHD B2xx user-settings interface. Stock UHD selects this interface only
when the caller requests `enable_user_regs`. The control words use the
existing settings and readback addresses. Legacy samples, stream IDs
and compatibility numbers are unchanged.

| UHD byte offset | 64-bit readback |
| --- | --- |
| 0x00 | Legacy user-register loopback scratch pair, reset to zero |
| 0x08 | ASCII `B21K` in bits 63–32, ABI major in bits 31–16, minor in bits 15–0 |
| 0x10 | Capability bitmap, bit 0 indicates image identity |
| 0x18 | 64-bit image build ID |
| 0x20–0x7f8 | Reserved. Readback returns zero. |

The current ABI is 1.0. Only the scratch pair at write addresses 0x00
and 0x04 accepts writes. UHD's user read selector is eight bits wide.
Keep caller offsets within the documented range. A zero build ID
indicates an unassigned build. The identifier is for inventory and
rollback checks. Verify the full image SHA-256 from the sidecar as well.

## Build

From the F2a worktree, use the F0b isolated build procedure and pass the
first 16 hexadecimal digits of the exact source commit after
`-tclargs`. This selects a reproducible, nonzero build ID. Use the
pinned Vivado and IP versions and record the ID and full source
commit in the image sidecar.

## Offline and board checks

The portable integration test sends control packets into the actual
radio-domain setting processor on both radios. It checks identity,
an unsupported address, attempted writes to identity, reset and
comparison with the disabled control. The asynchronous control FIFOs
and main DSP logic are outside that bench. The existing FIFO and
assembled DSP tests cover those components separately.

With stock UHD, use the explicit image path and probe normally first.
After validating normal RX and timed streaming, read each radio:

```fish
env PYTHONPATH="$uhd_lib/$python_dir/site-packages" python3 scripts/b210_extension.py     --serial BOARD_SERIAL --fpga f2a.bin --channel 0 --expect-build-id IMAGE_BUILD_ID
```

Use the UHD Python path described in [PLAN.md](../PLAN.md), and repeat
for channel 1. Check the UHD scratch-register loopback and reset the
FPGA. If either radio reports an unexpected ID, return to the F0b image
and repeat the baseline probe. Record the FX3 image hash and board
evidence for each run.

## Reproduce the archived candidate

Run from this worktree in the Nix shell.

```fish
set repo "$PWD"
set source_commit 199e05675f7b2d1282867c90e746681f6d05b9c2
mkdir -p .Xil
set out (mktemp -d "$repo/.Xil/f2a.XXXXXX")
git archive "$source_commit" fpga | tar -x -C "$out"
cd "$out"
env VIVADO_ROOT=$VIVADO_INSTALL \
    "$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/rebuild-control-2026.tcl" -tclargs 199e05675f7b2d12
sha256sum b200.bin
cd "$repo"
```

Run `scripts/verify-offline.sh`, `scripts/check_vendor_chains.py` and
`scripts/check_vendor_fifos.py` as described in [PLAN.md](../PLAN.md).
Use Vivado 2026.2 for the XSim checks and the routed checkpoint audit.
The [image sidecar](../bitstreams/b210-f2a-vivado-2026.2.md) records
the raw SHA-256, routed results and parent image for rollback.

The [evidence archive](../reports/evidence/f2a-vivado-2026.2.tar.gz) has
SHA-256 `b643cb7a51b24b71b5c2d2c3ff590b8d5dffd98de83142f9c7d6fe8b94b1bc88`.
All 53 members listed in its manifest were extracted and verified.
