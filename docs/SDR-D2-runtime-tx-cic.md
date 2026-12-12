# D2 runtime TX CIC quantisation

Parent D1 `c40ac54`. The TX interpolator can select the vendor
width reducer or ties-to-even rounding with signed saturation on
both I and Q. The rate table and output register are unchanged.
The RX mode remains independent. Reset selects vendor mode and
the TX setting ignores writes while the selected radio is running.

UHD user-register offset `0x88` is the TX mode, advertised by
extension capability bit 6. The existing D1 offset is unchanged.

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga d2.bin \
    --expect-build-id IMAGE_BUILD_ID --channel 0 --tx-cic-mode rne
```

The integer stream scoreboard compares both RX reducers and both
TX reducers across all 128 rates. The radio control bench checks
readback, reset, radio and RX mode isolation, invalid commands,
and blocking while TX runs. The assembled TX tone, timing and
board measurements are separate gates. Other narrowing operations
remain separate experiments.

## Assembled tone regression

Run the synthesized DUC against both quantisers using the same TX
tone and RX input. The comparison checks TX strobe cycles and
identical RX output and strobes. It records TX differences in I and
Q codes and relative power at interpolation rates one and seven
with zero, one or two halfband stages.

```fish
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_vendor_chains.py --compare-tx-rne "$out/chains"
```

On hardware, retain the same loaded image and host settings and
send the same timed burst in each mode. Use a dummy load or a
receiver path with the attenuation calculated from maximum TX
power and the receiver input limit. Compare gain, spectral shape,
and burst timing, and repeat the RX pattern check to detect a
regression. The existing D1 image is the rollback control.

## Further narrowing stages

The NNJ archive describes selected RX and TX changes without giving
the original HDL locations. The following inventory follows this
board's active DDC and DUC paths.

| Site | Current operation | Separate offline experiment |
| --- | --- | --- |
| RX CORDIC output | The registered 25-to-24-bit slice drops one LSB before the CIC. | Keep the existing pipeline stage and compare the vendor slice with signed ties-to-even. Exercise the top positive code, where rounding upward can overflow a plain 24-bit increment. |
| RX pre-scaler | The post-halfband 24-to-19-bit `round` is followed by registered clipping to 18 bits. | Change only the rounding rule. Check the 18-bit clip rail and scale headroom at the same gain across halfband settings. |
| RX final IQ | The 36-to-33-bit clip feeds a 33-to-16-bit `round_sd` with feedback. | Keep the feedback and valid latency in the experiment. Compare saturation, reset and spectrum over long records because changing the rounding rule can change the feedback sequence. |
| TX DAC output | The 36-to-33-bit clip is followed by floors at the DUC, radio, and AD9361 word boundaries. The selected path retains the top 12 bits. | Compare one saturating ties-to-even reducer at the physical DAC width with the existing sequence of slices. Keep the radio register and stop-mode value in the same clock cycle. Verify the final 12-bit words. |

Add one independently selectable mode per candidate and preserve
all earlier controls. The generic vendor `round` guards the
positive rail when dropping multiple bits. Its one-bit case lacks
that guard, so a new one-bit reducer needs an explicit saturation
check. The active RX CORDIC site currently uses a slice. The table
identifies a candidate edge case there, not a wrap in the existing
slice. The TX floor likewise cannot overflow by itself.

The assembled tests passed in both modes. RX output and both strobe
traces matched, and the vendor-mode trace matched D1 byte for byte.
At R7, enabling one or two halfbands changed up to two codes of
the 24-bit DUC output. The largest relative power change was about
0.00045 dB. The 12-bit words projected from the board's actual bit
slices matched in all six tone cases. These are digital model
results at one stimulus level. They do not establish RF performance.
