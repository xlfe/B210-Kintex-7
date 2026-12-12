# D2 final TX DAC rounding

The parent is RX output rounding at `d3f0b4d`. The AD9361
receives bits 23 through 12 of each signed 24-bit TX frontend
word in the parent. The new mode rounds that full word directly
to 12 bits with ties to even and saturation. It uses the existing
radio clock output register and passes the programmed idle word
in both modes. Vendor mode retains the original full register
value, including the unused low four bits. FPGA digital loopback
reads that register, so it also sees the rounded word when the
mode is enabled. The external RX path stays independent.

The mode resets to vendor on both radios. Capability bit 11
identifies this extension and user-register offset `0xB8` gives
mode readback. Stop the chosen radio's TX stream before setting
the mode. On the UHD handle that will stream TX, verify the image
build ID and call `set_tx_output_mode` from
[scripts/b210_extension.py](../scripts/b210_extension.py). For a
standalone register check in fish, use the same image and serial.

```fish
python3 scripts/b210_extension.py --serial "$serial" --fpga "$image" \
    --expect-build-id "$build_id" --channel 0 --tx-output-mode rne
```

The arithmetic bench checks every possible 12-bit floor code,
including both signs at the midpoint and full-scale saturation.
It also checks vendor and idle words and verifies the cycle of
the output register. The control bench checks the reset default,
invalid inputs and rejection of writes while TX is running.

```fish
python3 -m pytest -q tests/test_tx_dac_output.py tests/test_b210_extension.py
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_vendor_chains.py "$out/chains"
```

On the board, use a suitable dummy load or a loopback with
calculated attenuation. Compare vendor mode with the parent
image first. Use matching gain, sample rate, waveform and timed
burst commands. Then repeat with rounding enabled on each
radio. Record the gain and spectrum, burst start and stop times,
and RX continuity. Reload the archived RX output image for
rollback.

## Offline results

All 42 portable tests passed, including the 128-rate TX and RX
CIC stream regression. The assembled functional netlist passed
both DAC modes on all six tone cases, at CIC rates 1 and 7 with
zero, one or two halfbands. In each case rounding changed at
least one component in 768 of 1,024 output words. The bench
checked both DAC paths against their expected values at the
existing clock edge and at the first idle cycle. Its upstream
DDC/DUC trace matches the parent byte for byte. All 15 RX pattern
cases passed. Routing and the board checks remain open.
