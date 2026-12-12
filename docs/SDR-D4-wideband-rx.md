# D4 wideband FIR prototype

The prototype uses the independent 33-tap equiripple design in
`scripts/filter_experiment.py`. Normalise the floating taps by
their sum before Q15 quantisation. Correct the centre tap for
the remaining integer error. This meets unity at DC without
moving the whole floating DC error into the centre tap.

The equal-weight bank has 0.1371 dB modelled passband ripple
and 42.14 dB stopband rejection relative to DC. The weighted
banks show the ripple and rejection trade-off. The RTL and test
use the equal-weight bank. These are digital filter responses.

The scalar pipeline accepts one signed 24-bit input every
clock. Invalid cycles leave history unchanged. Its output
rounds to nearest even and saturates at 24 bits. It returns
valid six clocks after accepting a sample. Linear-phase group
delay is 16 valid samples. The Icarus scoreboard checked 8,291
outputs with an independent rational oracle, including
consecutive samples, gaps, reset, impulses and rail input.
Verilator lint passed. Vivado isolated synthesis inferred
35 LUTs and 24 DSPs for one component at a 16.276 ns clock
constraint. Stereo assembly and full-design routing are separate.

## Receive chain

Both radios support wideband filtering before output scaling.
It is off at reset and available with CIC rate one and no active
halfbands. For the 56 MS/s profile, configure the radio master
clock and RX rate to 56 MHz on the same UHD handle that will
stream. Then request the mode while stopped using
`set_wideband_rx` in [b210_extension.py](../scripts/b210_extension.py).
The helper returns requested and effective state. Capability
bit 13 and offset `0xC8` identify it. During active wideband RX,
the DDC keeps the rate configuration fixed.

For a standalone register check in fish, use the running image
and its build ID.

```fish
python3 scripts/b210_extension.py --serial "$serial" --fpga "$image" \
    --expect-build-id "$build_id" --channel 0 --wideband-rx on
```

The bypass adds no cycles. The enabled path adds
seven radio clocks relative to bypass, including the input
register edge, plus 16 final-rate samples of group delay.
With the vendor RX controller and framer, two timed seven-sample
bursts preserved their count and packet end markers. The first
sample timestamps moved from 101 and 191 clocks to 108 and 198
clocks. The packet test supplies a modelled full-rate strobe.
The framer retains its existing timestamp convention.

```fish
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_compensation_packets.py --wideband "$out/packets"
python3 scripts/check_vendor_chains.py --compare-wideband "$out/chains"
```

## 56 MS/s response and capture

The assembled DDC maintained one valid output per radio clock
through each measurement window. The measured response was
−0.136 dB at ±23.52 MHz and −42.30 dB at ±27.44 MHz, relative
to the bypass response. The complex response matched the
fixed-point bank and its 23-sample total delay. The largest
complex error, relative to unit gain, was 0.000040. These are
digital measurements of the assembled functional netlist.

```fish
python3 scripts/check_wideband_response.py "$out/chains/vendor_chains_netlist.v" "$out/response"
```

For board A/B captures, use `--wideband-rx off` or
`--wideband-rx on` with the same image, analogue settings and
stimulus. The capture tool fixes the master clock at 56 MHz,
sets the 56 MS/s rate, verifies the build ID, and checks the
effective mode on the handle that streams. It stores both
the mode and its nominal delays in `capture.json`.

```fish
python3 scripts/capture_iq.py wideband-on \
    --fpga "$image" --serial "$serial" --expect-build-id "$build_id" \
    --wideband-rx on --rate 56000000 --frequency 100000000 \
    --samples 1000000 --gain 20 --bandwidth 56000000 --stimulus-id calibrated-tone
```
