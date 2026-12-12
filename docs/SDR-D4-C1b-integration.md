# Qualify the combined D4 and C1b image on Linux

The candidate combines wideband RX, the DSP extension controls and the
GNSS clock measurements. Use the same receiver serial, RF stimulus,
gain, sample rate and analogue bandwidth throughout each comparison.
Keep the two parent images available so either group of features can
be tested independently.

1. Re-run the [wideband comparison](SDR-D4-wideband-rx.md) with the
   D4 + F3a image and the integration image. Check defaults, profile
   readback, passband and timing against that parent.
2. Re-run the [GNSS frequency comparison](SDR-C1b-frequency-correction.md)
   with the C1a FPGA image and C1b host tools, then with the integration
   image. Use the same independent reference. Record the settled RF
   error and the fallback during GNSS loss and recovery.
3. Capture with all three receive features enabled. Repeat with GNSS
   unavailable and verify that ADC telemetry and wideband RX still
   work when the capture records stock tuning.
4. If a check fails, reload the relevant parent image by serial and
   repeat the same test. Record both image hashes, UHD version, FX3
   hash, stimulus and failure before advancing.

Run the combined capture from the integration worktree in fish.
Set `image` to the decompressed candidate, `serial` to the receiver,
`build_id` to the sidecar build ID, and `pps_edge_bound_ns` to the
measured or specified PPS edge uncertainty.

```fish
python3 scripts/capture_iq.py combined-rx \
    --fpga "$image" --serial "$serial" --channel 0 --clock internal \
    --stimulus-id combined-reference-tone --samples 1000000 \
    --rate 56000000 --frequency 100000000 --gain 20 --bandwidth 40000000 \
    --wideband-rx on --expect-build-id "$build_id" \
    --expect-adc-build-id "$build_id" --clock-correction-build-id "$build_id" \
    --pps-edge-bound-ns "$pps_edge_bound_ns"
```

Keep `capture.json` with the IQ file. Check that `wideband_rx` confirms
the active profile, `adc_telemetry` contains a snapshot for the same
capture, and `clock_correction` records either an applied estimate or the
reason for fallback. Keep the requested and read-back frequencies for
comparison to the measured tone.

The [C1a rollback image](../bitstreams/b210-c1a-vivado-2026.2.bin.gz)
is the image used by C1b. The D4 + F3a rollback image is on the
`sdr/d4-f3a-integration` branch at `d0a38f6`. Use the stock UHD image
loader and select the serial explicitly when both boards are attached.
