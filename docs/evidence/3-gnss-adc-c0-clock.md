# Evidence: GNSS, PPS, ADC monitoring, C0 and clock correction

This commit corresponds to the F4a–F4c, F5, C0, C1a and C1b stages,
integrated with the DSP fixes as the D4+C1b image. Each stage was
built and checked offline, then tested on a production board. Board
serial numbers, device identifiers and GNSS positions are omitted.

## Routed results of the stage images

| Stage | Setup slack | Hold slack | Offline tests |
| --- | ---: | ---: | --- |
| F4a GNSS UART | +1.841 ns | +0.032 ns | The FPGA bench preserved GP and GN sentences. Both released UHD GPS parsers reported GGA and fix status. |
| F4b PPS sources | +1.529 ns | +0.022 ns | GNSS, MMCX, internal and none follow the UHD setting. Source health, loss, recovery and a timed update on both timekeepers verified. Four inherited critical PPS rows removed. |
| F4c automatic PPS | +1.470 ns | +0.048 ns | Coincidence, offset handoff, bad-period rejection, loss and recovery tests passed. |
| F5 ADC monitoring | +2.354 ns | +0.054 ns | 43 portable tests. Two FIFO clock ratios passed the ADC snapshot test. Assembled DSP trace matches F4c byte for byte. |
| C0 extension transport | +2.622 ns | +0.050 ns | 50 portable tests, four FIFO cases, two ADC clock-crossing cases, five pattern modes and a production-depth GPIF test. Independent CDC and timing audits passed. |
| C1a GNSS clock measurement | +2.472 ns | +0.017 ns | 55 portable tests, vendor crossings and independent routed audits. |
| C1b frequency correction | — (host) | — | 60 portable tests. RX and TX tuning signs verified in mock tests. |
| **D4 + C1b integration (this commit)** | **+2.282 ns** | **+0.052 ns** | Zero failing endpoints. Detailed CDC rows match C1a with no ignored exceptions. The assembled DDC/DUC trace matches D4 + F3a byte for byte. 82 tests passed, including the combined identity and register test, and capture tests with wideband RX and GNSS correction on one UHD handle, with fallback when no reference is healthy. |

## Board results

- **GNSS and PPS:** GNSS reception, PPS routing, automatic selection
  and UTC assignment passed. After board power was removed and
  restored, GNSS lock returned 73.75 seconds after the USB 3 start.
  Automatic selection fell back on antenna loss and reselected GNSS on
  recovery, with no external PPS connected.
- **ADC monitoring and C0:** the ADC controls worked, and C0 streaming
  coexisted with stock UHD receive.
- **Clock measurement and correction:** contiguous PPS measurements,
  live correction and simulated fallback passed. A warm-up trace after
  power removal captured 723 consecutive qualified PPS intervals.
  Physical loss of the GNSS reference and recovery of the correction
  passed.
- **Not yet measured:** external-PPS failover (needs a PPS source),
  absolute ADC clipping level, and an independent check of the
  corrected frequency (both need calibrated equipment).
