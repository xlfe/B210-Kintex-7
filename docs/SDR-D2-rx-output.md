# D2 final RX IQ rounding

Parent `fc47663`. This stage adds selectable ties-to-even rounding
at the 33-to-16-bit sigma-delta output. The original quantiser is
the reset default. The saturation before the feedback sum, the
feedback subtraction, and the two valid register stages remain in
place. When the mode changes with RX stopped, the feedback sum
clears so the next stream starts a new quantisation epoch. The
settings for the preceding stages remain independent.

Capability bit 10 and user-register offset `0xB0` identify the
mode. Stop RX before writing the mode and verify the readback.

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga d2-rx-output.bin \
    --expect-build-id IMAGE_BUILD_ID --channel 0 --rx-output-mode rne
```

The portable test compares 26,310 cycles against a rational oracle.
It covers both modes, signed ties, rails, valid gaps, feedback,
resets, mode switches, and the exact valid cycle. The radio
control bench checks the two radios, invalid commands, and write
rejection during RX. Both six-case assembled tone runs and all
15 pattern cases passed. Vendor mode matches the parent trace byte
for byte. With rounding enabled, the tone changes by at most one IQ
code per component. The largest change in mean across those fixtures
is 0.0271 code. The R1 impulse arrives after 38 radio clocks in both
modes. RF comparisons remain open.

Run the assembled tone and pattern tests in fish.

```fish
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_vendor_chains.py --compare-rx-output "$out/chains"
python3 scripts/check_rx_pattern_chains.py --rx-output \
    "$out/chains/vendor_chains_netlist.v" "$out/pattern"
```

The [image sidecar](../bitstreams/b210-d2-rx-output-vivado-2026.2.md)
records the routed results and rollback.
