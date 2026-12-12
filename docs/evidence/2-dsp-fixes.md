# Evidence: DSP fixes

This commit corresponds to the D1–D4 stages, integrated with the F3a
clock-crossing constraints. Each stage was built and checked offline.
The integrated image was then tested on a production board. Board
serial numbers and device identifiers are omitted.

## Routed results of the stage images

| Stage | Setup slack | Hold slack | Offline tests |
| --- | ---: | ---: | --- |
| D1 RX CIC rounding | +1.711 ns | +0.037 ns | 35 portable tests. Both modes passed a 128-rate registered oracle. Assembled traces match the parent for the test tone. |
| D2 TX CIC | +1.211 ns | +0.026 ns | 37 portable tests. Assembled tones preserved RX, strobe timing and projected DAC words. |
| D2 RX CORDIC | +2.900 ns | +0.030 ns | 38 portable tests. Final IQ matched the parent for the test tone. |
| D2 RX pre-scaler | +1.715 ns | +0.033 ns | 39 portable tests. Tone traces match the parent. |
| D2 RX output | +1.231 ns | +0.025 ns | 40 portable tests. Vendor-mode trace matches the parent. |
| D2 TX output | +1.108 ns | +0.049 ns | 42 portable tests. Both DAC modes passed six assembled tone cases. |
| D3 CIC compensation | +2.541 ns | +0.033 ns | 48 portable tests. The R7 sweep through 0.42 of output Fs matches the model within 0.0022 dB. |
| D4 wideband FIR | +3.164 ns | +0.030 ns | 52 portable tests. At 56 MS/s: −0.136 dB at ±23.52 MHz and −42.30 dB at ±27.44 MHz relative to bypass. Timed packets added seven radio clocks with sample counts preserved. |
| **D4 + F3a integration (this commit)** | **+2.801 ns** | **+0.046 ns** | All 20 max-delay and 20 bus-skew checks passed. All 264 timed Gray-pointer entries match F3a. D3 and D4 traces and passband sweeps match both parents exactly. |

Every stage also passed the four vendor FIFO scoreboards and all RX
test-pattern cases.

## Board results

- D1 timed and terminated-input comparisons passed. Paired captures
  with the vendor and rounding modes showed no measurable change in
  DC or noise at the tested settings, which the stage allows.
- D2 receive controls, D3 and D4 digital response and timing, and
  sustained D4 receive passed.
- Not yet measured: D2 transmit on air, and calibrated RF response.
  Both need a conducted test setup with attenuators.
