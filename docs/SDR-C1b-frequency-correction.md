# C1b host frequency correction

Parent C1a `836aad8`. The optional host tune helper uses the
reference error to scale the RF oscillator and the radio clock
error to scale DSP tuning and the reported sample rate. UHD adds
the TX DSP readback to RF and subtracts RX DSP readback. The helper
uses that sign convention and computes the DSP request from the
actual RF readback after quantisation.

Call the helper on a stopped radio. Pass a fresh healthy C1a
measurement from the same device and clock configuration. Its
reported centre and sample rate are predictions from measured
clock error and UHD readback. A separate reference is needed to
measure residual RF error. When C1a provides no estimate, a new
tune uses the stock UHD policy. The helper makes no autonomous
retune on loss or return of GNSS.

Offline tests use both UHD sign conventions and a quantised RF
readback. The physical PLL scaling, corrected tuning residual,
rate estimate through warm-up, and GNSS loss and recovery remain
board checks.

## Capture with a fresh estimate

Use the C1a image and supply its build ID. Supply the measured or
specified PPS edge uncertainty for the test setup. The following
command uses 20 ns as an example.

```fish
python3 scripts/capture_iq.py corrected-rx \
    --fpga "$image" --serial "$serial" --clock internal \
    --stimulus-id reference-tone --samples 1000000 --rate 1000000 \
    --frequency 100000000 --gain 20 --bandwidth 1500000 \
    --clock-correction-build-id "$build_id" --pps-edge-bound-ns 20
```

The capture tool sets the clock source and sample rate, measures the
C1a counters on the same device, then tunes before starting the stream.
By default it requests 20 contiguous PPS intervals and allows 60
seconds to collect them. If that window is unavailable, the tool
uses stock tuning and records the fallback in the sidecar.

The `clock_correction` sidecar entry stores the raw counts, uncertainty
bounds, tuning readback and estimated physical centre and sample rate.
Capture timestamps and the main sample-rate field use the nominal
UHD rate so timestamp checks use the same scale as UHD.
