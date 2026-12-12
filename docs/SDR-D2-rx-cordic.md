# D2 RX CORDIC output rounding

Parent `ac4be77` retains both runtime CIC controls. This candidate
changes one operation, the registered 25-to-24-bit reduction between
the receive CORDIC and CIC. The vendor slice remains the reset
default. RNE increments an odd floor on an exact tie, with an
explicit guard on the positive rail. The original pipeline register
still clocks both I and Q.

Capability bit 7 advertises the control, at UHD user offset `0x90`.
A mode write is accepted only while RX is stopped. The device
must return the requested mode before capture.

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga d2-rx-cordic.bin \
    --expect-build-id IMAGE_BUILD_ID --channel 0 --rx-cordic-mode rne
```

The portable bench drives the real CORDIC output nets and observes
the existing register. It checks signed ties, exact values, rails,
near-rail values, both I and Q, and the clock edge on which the
output changes. The radio settings bench checks mode isolation,
reset, invalid writes and writes during RX. Assembled DDC,
routed timing and the RF comparison are separate gates.

The six assembled tone cases passed in both modes with identical
TX codes, strobe cycles and final RX IQ for the tested tone. The
default trace also matched D2 byte for byte. The five pattern modes
passed in vendor mode at R1 and in CORDIC RNE at R1 and R7, including
the R1 impulse after 38 clocks. These simulations establish the
digital behaviour at the test settings. The RF effect remains open.

```fish
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_vendor_chains.py --compare-rx-cordic "$out/chains"
python3 scripts/check_rx_pattern_chains.py --rx-cordic \
    "$out/chains/vendor_chains_netlist.v" "$out/pattern"
```
