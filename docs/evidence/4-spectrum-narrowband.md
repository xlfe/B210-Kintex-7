# Evidence: FPGA spectrum, survey and narrowband receivers

This commit corresponds to the C2a, C2b and C2c stages, integrated with
the earlier stages as the D4+C2c image, plus GNSS sentence translation.
Board serial numbers and device identifiers are omitted.

## Routed results

| Metric | D4 + C1b (commit 3) | C2c alone | D4 + C2c |
| --- | ---: | ---: | ---: |
| Setup slack | +2.282 ns | +0.893 ns | +1.244 ns |
| Hold slack | +0.052 ns | +0.024 ns | +0.013 ns |
| Failing setup / hold endpoints | 0 / 0 | 0 / 0 | 0 / 0 |
| Slice LUTs | 33,248 | 113,310 | 115,590 |
| BRAM tiles | 110.5 | 426.5 | 426.5 |
| DSPs | 224 | 508 | 632 |

All 4,076 timed max-delay paths pass with at least +8.706 ns slack.
All 62 bus-skew checks passed, and no timing exceptions were ignored.

## Offline tests

- 216 portable tests passed for the integration.
- XSim passed the mixed GPIF packet comparison, the C2c complete-block
  FIFO check, four vendor FIFO scoreboards, and the ADC and reference
  clock readbacks.
- The assembled DDC/DUC trace, wideband sweep and CIC compensation
  response match the commit 3 image byte for byte.
- C2c models: quantised stopband below −76 dB across the sampled
  response grid; eight-channel isolation; retuning one receiver left
  the other seven bit exact.
- GNSS translation: all three GNSS RTL tests passed, including UART
  framing, malformed sentences and back-pressure.

## Board results

- Digital spectrum and joint receive passed. Survey stitching passed
  with three stationary FM broadcasts.
- All eight C2c receivers passed isolated digital-tone checks, and a
  live single-lane retune left the other seven receivers' epochs
  contiguous.
- Opening UHD directly at a 56 MHz master clock failed with these
  receivers present. Starting at 16 MHz and changing the clock after
  opening passed. A later investigation traced the failure to these
  receivers; commit 5 removes them.
- Full-rate wideband receive together with all eight receivers lost
  samples. This is the result that led to the capability-mode
  redesign in commit 5.
- Not yet measured: analogue settling and calibrated input response,
  which need an independent signal source.
