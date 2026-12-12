# D1 runtime RX CIC quantisation

F2b `bf7e41d` is the parent. Its RX pattern generator provides
repeatable input for comparing the two reducer modes in one image.

The receive CIC can use the existing truncating slice or round to
nearest with ties to even and signed saturation. Both modes use the
same rate, normalisation shift, output register and strobe. Apply
the mode to both I and Q of the selected radio. The reset default is
vendor mode. The command accepts only 0 or 1 and ignores writes while
that radio is running. Stop RX before switching and restart with the
same stream settings.

Extension capability bit 5 identifies the control. The read and write
offset is `0x80` through UHD user registers. Read back the mode before
resuming the capture. The F2a build identity must match before the CLI
will write a mode.

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga d1.bin \
    --expect-build-id IMAGE_BUILD_ID --channel 0 --rx-cic-mode rne
```

The arithmetic test drives both modes over all 128 rates with signed
ties, adjacent codes, rails and random inputs. The vendor stream
scoreboard checks the original registered RX and TX results through
all rates. The radio controls bench checks capability, reset default,
readback, invalid commands, writes during RX and radio isolation.
The assembled candidate-mode streams, final-stream DC estimate and
routed gates remain open.

The registered stream test also compares both RX reducers and the
vendor TX interpolator to the integer oracle over 115,840 input
cycles covering all 128 rates. It checks every output cycle,
including the values held between strobes.

Run the assembled simulation in both modes with Vivado 2026.2.

```fish
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_vendor_chains.py --compare-rne "$out/chains"
```

The comparison checks RX and TX strobe cycles, exact TX output,
and exact equality of the R1 RX trace for the simulated stimulus.
It reports the change in the mean I and Q codes after the complete
DDC at R7. These figures describe a deterministic simulated tone,
with the mixer moving the tone to DC. The result cannot establish
the RF front end's residual DC or the benefit on a board.

## Paired RF capture

Use the paired mode to keep one UHD device and one set of tuning,
gain, antenna and DC correction settings across the experiment. With
RX stopped, it writes and reads back the mode, then creates a fresh
RX streamer for the segment. Specify the same image and channel for
the whole run.

```fish
python3 scripts/capture_iq.py d1-rf-pairs --serial BOARD_SERIAL --fpga d1.bin \
    --expect-build-id IMAGE_BUILD_ID --rx-cic-pairs 12 --rx-cic-seed 210 \
    --stimulus-id TERMINATED_RX --channel 0 --samples SAMPLE_COUNT \
    --rate OUTPUT_RATE --frequency CENTRE_HZ --gain GAIN_DB \
    --bandwidth BANDWIDTH_HZ --dc-tracking off
```

The output contains the seeded order and a separate IQ file and
sidecar for each segment. Check capture errors, overflow and
discontinuity fields before comparing any pair. The simulator result
can guide the expected scale of the arithmetic effect. Report the
paired complex DC difference and uncertainty from the RF data.

The six assembled cases passed. At the simulated tone amplitude and
scale, all 1,792 R1 output samples and all 256 R7 output samples
matched between modes. The mean I and Q differences were zero output
codes in each case. Vendor output also matched the archived F2b
trace byte for byte. This was one stimulus and scale setting. The
separate CIC-level scoreboard exercises values that do change under
rounding.

Analyse the paired RF captures after acquisition.

```fish
python3 scripts/receiver_measure.py cic-pairs d1-rf-pairs d1-rf-results
```

The analyser checks stage provenance, unchanged RF conditions, and
continuous complete captures. It reports both complex DC vectors per
pair, with marginal 95% paired Student t intervals for the I, Q and
magnitude differences across acquisitions. Interpret the intervals
under the assumption that the pair differences are independent.
