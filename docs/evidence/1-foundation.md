# Evidence: foundation

This commit corresponds to the F0b, F2a, F2b and F3a stages. Each
stage was built and checked offline, then tested on a production
B210 Kintex-7 board. Board serial numbers and device identifiers are
omitted.

## Build reproducibility (F0b)

| Check | Result |
| --- | --- |
| Vivado 2026.2 IP upgrade of the vendor project | Built and routed |
| Two fresh builds compared | Identical raw image, SHA-256 `931e1963a048aa915bb33dcee1178d5d03672004ff8d6aaa6947ccfdb49d8d9a` |
| Routed setup / hold slack | +2.156 ns / +0.036 ns |
| Slice LUTs, BRAM tiles, DSPs | 28,957, 110.5, 100 (vendor 2024.1 build: 29,067, 110.5, 100) |

## Routed results of the stage images

| Stage | Build ID | Setup slack | Hold slack | Offline tests |
| --- | --- | ---: | ---: | --- |
| F2a control and identity | `199e05675f7b2d12` | +1.646 ns | +0.033 ns | 32 portable tests and four vendor FIFO scoreboards passed. Six assembled DDC/DUC cases matched the base image byte for byte. |
| F2b test patterns | `4f0a2434abb7386a` | +0.611 ns | +0.048 ns | 33 portable tests passed. All five pattern modes matched the DDC reference. |
| F3a clock-crossing constraints | `a0a589a267f320a1` | +1.691 ns | +0.037 ns | 20 FIFO max-delay and bus-skew checks passed. 264 routed Gray-pointer clock pairs and pins match the inventory. |

## Board results

- **Identity:** F2a identity and scratch-register isolation passed on
  both channels. Stock UHD 4.9 and 4.11 both worked with the image.
- **Test patterns:** constant, tone, PRBS and impulse patterns passed
  on both channels in both capture orders. The timed impulse was bit
  exact over 448 samples per channel. Constant, tone and PRBS differed
  by at most one count per component, from DDC rounding.
- **Timing:** the RX start offset matched across 18 timed
  acquisitions.
- **Continuity:** F3a matched F2b in timed RX on both channels. It
  passed 60 seconds at 15.36 MS/s per channel with both channels
  active, and three consecutive 60-second runs at 56 MS/s. A later
  rerun under controlled CPU load passed on F2b and F3a.
