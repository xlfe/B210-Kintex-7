# Evidence: lane-free wideband image

This branch is the source of the released wideband image. It was
built, reproduced byte for byte, and qualified on two production
boards. Board serial numbers and device identifiers are omitted.

## Build

| Item | Result |
| --- | --- |
| Build ID | `5c12000000000021` |
| Vivado | 2026.2, Linux build 6713330, part `xc7k325tffg676-2` |
| Raw image SHA-256 | `8874471658b62e4af6e681b50f4c85bfcde94d1bb27b163c19ba3d0882966ce6` (7,481,032 bytes) |
| Reproduction | An independent rebuild from this source matched the released image byte for byte |
| Setup / hold slack | +1.160 ns / +0.030 ns |
| Failing setup, hold and pulse-width endpoints | 0 / 0 / 0 |
| Slice LUTs, BRAM tiles, DSPs | 45,178, 294.5, 312 |

## Board qualification

All windows passed the continuity gate: zero timestamp gaps,
overruns, sequence errors and drops, and at most ten UHD timeouts per
window.

| Check | Board A | Board B |
| --- | --- | --- |
| Direct UHD start, stock UHD | 80 of 80 | 20 of 20 at 56 MHz and 20 of 20 at 30.72 MHz |
| SC12 rail and ramp packing at 56 MS/s | All 65,536 samples matched | All 65,536 samples matched |
| Ten 60-second windows, 56 MS/s SC12 | 10 of 10 | 10 of 10 |
| Six 10-minute windows, 56 MS/s SC12, quiet host | 6 of 6 | 6 of 6 |
| SC12 noise cost against SC16, terminated input | — | +0.006 to +0.046 dB |
| Dual-channel SC16 and SC12, 15.36 MS/s per channel | — | Clean 60-second windows |

**Host load matters at full rate.** Board A lost samples during
deliberate host CPU load spikes at 56 MS/s SC12. Use a quiet host for
full-rate wideband: no builds, heavy CPU work or bulk I/O.

**Not qualified on this image:** 56 MS/s SC16 over long runs (it ran
cleanly in short tests on earlier images of the same receive path),
a conducted tone and spur comparison, and a payload error bound
measured on this exact image. The GPIF timing fix is the same as in
the capability image.
