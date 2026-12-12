# Evidence: capability mode and release fixes

This commit is the source of the released Mixed N=8 capability image.
It was built, reproduced byte for byte, and qualified on two
production boards. Board serial numbers and device identifiers are
omitted.

## Build

| Item | Result |
| --- | --- |
| Build ID | `ca08000000000006` |
| Vivado | 2026.2, Linux build 6713330, part `xc7k325tffg676-2` |
| Raw image SHA-256 | `548f4309319a1a178ee1e6324ddbf4c02b0b4ac745249ecdb8cfa099d1ad566f` (9,245,380 bytes) |
| Reproduction | An independent rebuild from this source matched the released image byte for byte |
| Setup slack at 224 MHz | +0.101 ns |
| Hold slack | +0.023 ns |
| Failing setup, hold and pulse-width endpoints | 0 / 0 / 0 |
| Slice LUTs, BRAM tiles, DSPs | 104,062, 266.5, 390 |

**CDC.** The report for this exact image has 36 critical rows: 32
one-bit crossings and 4 fanout findings, inherited from the base
design. They are listed for review, and no failure has been traced to
them.

## GPIF timing

The forwarded clock phase was swept on both boards. The vendor phase
sat at one edge of the clean window: retarding it by 0.125 ns broke
control traffic. The released phase leaves 3.375 ns retard and
3.125 ns advance margin on one board, and 3.375 ns both ways on the
other.

With the vendor phase, one board corrupted up to about 0.3 packets
per million, varying by session, and the other about 7% of packets,
at 300 MB/s.
With the released phase, matched soaks on both boards found no errors.
The IQ-pattern diagnostic, which shares this image's GPIF pin
bindings, checked about 45 million packets without error. That bounds
the rate at about 0.07 per million packets (one-sided 95%).

## Board qualification

All results passed the continuity gate: zero timestamp gaps,
overruns, sequence errors, FPGA drops, host copy drops and IQ
mismatches, and at most ten UHD timeouts per window.

| Check | Board A | Board B |
| --- | --- | --- |
| Direct UHD start at 56 MHz | 20 of 20 | 20 of 20 |
| Six 10-minute windows, ordinary RX off | Passed | Passed |
| Six 10-minute windows, ordinary RX at 1 MS/s | Passed (two isolated UHD timeouts, no loss) | Passed |
| Ten consecutive 60-second windows | 10 of 10 | — |
| Lane retune and rate change while streaming | Other seven lanes kept their epochs | Same |
| Application pauses of 1, 5 and 10 ms | Absorbed with no loss | Absorbed with no loss |
| IQ content check (pattern diagnostic image) | — | Six clean 10-minute windows |
| SC12 rail and ramp packing (on the SC12 diagnostic images, same packer source) | All 65,536 samples matched | All 65,536 samples matched |

The workstation in these tests was a desktop Linux host on USB 3.
Qualification on a low-power host is a separate, later step.
