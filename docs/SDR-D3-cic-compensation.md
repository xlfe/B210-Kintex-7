# D3 CIC compensation

The parent is D2 TX DAC rounding at `f125dac`. The standalone
stereo filter runs at the final decimation rate. It bypasses
when disabled or at R1. For R2 through R128 it uses an 11-tap
symmetric FIR with six coefficient values per row. Rows are
selected by the CIC rate and the number of active halfbands.
Every row has unity DC gain in Q15. The accumulator uses 45
signed bits and the output rounds to nearest even and saturates
to the 24-bit rails. The manifest records the worst-case input
headroom for each row.

The taps include the measured default halfband responses.
At R7 the modelled ripple through 0.42 of final output Fs is
0.233 dB, 0.051 dB and 0.033 dB for zero, one and two halfbands.
The hardware bank covers 381 rows. The other 381 rows model
R129 through R255.

Recreate and check the bank in fish.

```fish
set out (mktemp -d)
python3 scripts/design_compensation.py "$out/bank.json" \
    --halfband-impulse tests/fixtures/d3/measured-halfbands.json
cmp "$out/bank.json" tests/fixtures/d3/combined-bank.json
python3 scripts/pack_compensation_rom.py "$out/bank.json" "$out/cic_compensation.mem"
python3 -m pytest -q tests/test_cic_compensation.py
```

The RTL checks all 1,024 rate and halfband code combinations and
24,765 arithmetic outputs. The stereo test covers bypass, exact
valid timing and restart. Vivado 2026.2 also synthesised the
isolated stereo wrapper using 347 LUTs and 14 DSPs. These are
out-of-context synthesis figures.

## Receive chain

The production filter sits after the selected halfband path and
before pre-scaler rounding. Its bypass adds no cycle. On the UHD
handle that will receive, configure the rate and enable the filter
while stopped. Capability bit 12 and register offset `0xC0`
identify it. The readback distinguishes request and effective
state, including R1 and invalidation after a halfband reload.

```fish
python3 scripts/b210_extension.py --serial "$serial" --fpga "$image" \
    --expect-build-id "$build_id" --channel 0 --cic-compensation on
```

Use the helper on the streaming handle for a capture. The command
above is a standalone register check. During compensated RX the
DDC blocks writes to the rate and halfband reload controls.
A stopped reload marks that halfband as ineligible until the FPGA
image reloads. The CIC-only bank remains eligible.

## Assembled latency and timed bursts

In the assembled DDC the enabled path adds five radio clocks
relative to bypass at R7, with zero, one or two halfbands.
Four clocks elapse from the FIR's input register edge to its
output. The input register edge adds the fifth clock relative
to the direct path. The assembled R1 traces agree byte for byte
with the bypass path. TX data and strobes agree in all six cases,
and the default trace matches the D2 parent.

Keep the vendor timestamp convention, which tags the first
sample at the framer. In the isolated packet test at R7, two
timed seven-sample bursts kept their sample counts and end of
burst markers. The timestamps moved from 105 and 196 clocks
to 110 and 201. For steady-state signal alignment, account for
the five extra radio clocks plus five final-rate samples of
group delay. At the start of each burst the filter uses zero
history. Its tail is not flushed as extra output samples after
the requested count.

```fish
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_vendor_chains.py --compare-compensation "$out/chains"
python3 scripts/check_compensation_packets.py "$out/packets"
```

The packet bench uses the vendor RX control and framer with a
modelled decimator cadence. The full DDC cadence is checked
separately using the assembled functional netlist. A physical
timed-capture check and full routed audit remain open.


## Assembled passband sweep

The XSim sweep used DC and tones at 0.21, 0.35 and 0.42 of
the final sample rate. Each measurement used 16 output samples
after discarding the first 64. Gain is relative to each mode's
DC response. Across all tested points the largest model
difference was 0.0022 dB.

| Active halfbands at R7 | Bypass at 0.42 Fs | Compensated at 0.42 Fs |
| --- | ---: | ---: |
| 0 | −10.537 dB | −0.169 dB |
| 1 | −2.528 dB | −0.041 dB |
| 2 | −0.641 dB | −0.027 dB |

```fish
python3 scripts/check_compensation_edge.py "$out/chains/vendor_chains_netlist.v" "$out/edge"
```
