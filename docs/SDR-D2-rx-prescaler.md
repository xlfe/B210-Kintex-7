# D2 RX pre-scaler rounding

Parent `c56eac7`. This candidate changes only the 24-to-19-bit
quantiser after halfband decimation. It preserves the 18-bit clip,
multiplier gain, clock enable and strobe. Vendor mode retains the
existing round-to-nearest rule. RNE changes how exact ties are rounded.

Capability bit 9 and UHD user-register offset `0xA8` select the
per-radio mode. Reset selects vendor mode. Change it while RX is stopped.

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga d2-rx-prescale.bin \
    --expect-build-id IMAGE_BUILD_ID --channel 0 --rx-prescale-mode rne
```

The portable bench drives both I and Q at the pre-scaler boundary and
checks ties, neighbouring values, saturation and the existing strobe
latency. It also confirmed an inherited detail. The unsized
`STROBED=1` parameter makes `~STROBED` nonzero, so the clip register
can update on an invalid cycle. The multiplier still uses the valid
strobe. This candidate preserves that behaviour. Assembled and routed
checks remain open.

## Assembled checks

Run the same tone through both pre-scaler modes and compare the
output IQ codes. The check requires identical RX and TX strobe
cycles and identical TX data. Repeat the five receive patterns with
pre-scaler RNE enabled at R1 and R7.

```fish
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_vendor_chains.py --compare-rx-prescale "$out/chains"
python3 scripts/check_rx_pattern_chains.py --rx-prescale \
    "$out/chains/vendor_chains_netlist.v" "$out/pattern"
```

Both six-case tone traces matched the archived CORDIC control byte
for byte at the simulated settings. All fifteen pattern cases passed.
The R1 impulse reached the output after 38 radio clocks in both
pre-scaler modes. These are digital measurements. The RF comparison
remains pending.
