# C2c narrowband receiver reference

The reference uses the C2a tap's 56 MHz signed 12-bit IQ. It models up
to eight independent receive channels from one radio tap. Each sets
its own 32-bit phase increment and decimation. A positive offset
moves a tone above the RF LO towards output baseband.

A symmetric Kaiser FIR uses signed coefficients scaled by 2²². Its
quantised coefficients sum to one in that scale. The reference
quantises the mixer to 17 fractional bits and rounds the final
component values to even. The floating-point operations accumulate
exact integer sums within the model's 53-bit precision bound.

| Decimation | Output rate | FIR taps | Group delay | Max passband deviation | Max stopband level |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 28 | 2 MS/s | 449 | 224 radio ticks | 0.00234 dB | −76.80 dB |
| 56 | 1 MS/s | 897 | 448 radio ticks | 0.00240 dB | −76.94 dB |
| 112 | 0.5 MS/s | 1,793 | 896 radio ticks | 0.00235 dB | −77.70 dB |

These values use a 65,536-point frequency-response grid. The
passband extends to 0.18 of the output rate and the stopband
starts at 0.50. Output timestamps refer to the aperture centre
after removing group delay. The reference excludes startup samples
that lack a full filter window.

The eight-channel test injects distinct tones and changes one
receiver's frequency and decimation. The seven other outputs
match byte for byte. Other tests cover the expected gain and
frequency, alias suppression and the unsigned radio tick boundary.

The direct polyphase schedule would need about 257 real FIR
multiply-accumulates per input clock across eight channels. Using
tap symmetry reduces the multiplier demand, but memory ports,
routing, mixer scheduling and the remaining C2a BRAM budget still
need implementation measurements. At the highest output rate,
eight `sc16` streams would carry 64 MB/s before framing. Verify
that the extension can carry this traffic and preserve stock
stream priority before choosing the routed channel count.

```fish
python3 -m pytest -q tests/test_narrowband_reference.py
```

Filter RTL, stream framing, resource use and post-route timing remain
open. The eventual board test uses several known tones and records
losses alongside stock stream and host CPU measurements.

## Mixer RTL

The standalone mixer uses a 32-bit phase accumulator with a
12-bit lookup index and a quarter-wave Q17 sine table. The positive
and negative unit values fit without saturation in its signed
19-bit oscillator outputs. It carries the 32-bit mixing results
into the planned filter without a rounding step and forwards the
original sample tick two clocks after the input. Phase advances
through input-valid gaps. A new tuning epoch can load a phase seed
on its first sample.

The Icarus test compares every valid output with the Python model.
The vectors cover all quadrants, a negative phase increment,
retuning, signed ADC extremes, gaps and tick wraparound.

## Folded FIR arithmetic

The FIR arithmetic uses the coefficient symmetry to multiply eight
sample pairs per radio clock. It accepts the centre tap on one cycle
per window. The mixer precision is preserved through the pair sums
and products. The accumulator removes 39 fractional bits only after
the last group, using ties-to-even rounding and signed 16-bit
saturation. The output carries the aperture tick supplied with the
last group.

At all three rates the tap count is `16 * decimation + 1`. This
requires exactly one eight-pair group per clock over the decimation
period. The arithmetic accepts gaps and retains the partial sum
until a valid last group. The sample-history scheduler still needs
to demonstrate that it can issue every group on time while writing
new samples. Resource estimates for the multiplier lanes do not
include the sample RAMs, coefficients, or routing.

The RTL test uses an independent full dot product for each rate,
then checks rounding ties of both signs, saturation and timestamp
propagation.

## Sample history RTL

Seventeen banks store consecutive blocks of input samples. The
scheduler writes one sample every radio clock and uses one read
port per bank. At phase zero the newest sample bypasses the RAM,
and the scheduler reads the centre tap and the other 15 samples.
At later phases it reads the younger half of each symmetric pair
at the mirrored address and the older half at the current phase.
No RAM output depends on a simultaneous read and write to the same
address.

The rate setting stays constant during an input epoch. A gap
invalidates the stored history. A complete window already submitted
to the arithmetic can still drain. A deliberate restart also clears
the arithmetic pipeline. The radio wrapper must apply the restart
when it changes rate or changes the timebase.

The combined mixer, history and FIR test processes continuous input
at each rate. It changes frequency and rate after a gap and compares
each I, Q and aperture timestamp with the reference. Crossing constraints and stream transport still need verification.


## Eight receive channels

The receiver bank accepts separate radio-domain configurations.
Applying one configuration starts a new epoch for that channel and
clears its mixer and history. It preserves the other channels'
configuration, history and timestamps. The combined RTL test feeds
the same waveform to eight receivers at mixed rates and retunes one
mid-stream. The other seven channels and the new epoch match the
independent model bit for bit.

The initial single-channel history and FIR mapping used 19 BRAM tiles
before adding the mixer. Replicating that mapping eight times beside
C2a would exceed the device's 445 tiles. The receiver bank places the
coefficient table and two of the 17 history banks per channel in
distributed memory. The remaining banks use BRAM. Eight-channel
synthesis will measure this trade-off before project integration.

## C0 wire format

Each C2c packet is 560 bytes, including the timestamped C0 CHDR
header and 128 little-endian signed IQ pairs. Its `C2NB` header
carries the source radio, receiver number, decimation, configuration
epoch, stream sequence, cumulative dropped-sample count and the
56 MHz radio rate. The CHDR timestamp is the first sample's aperture
centre. One complete block must be reserved before the bus packetiser
accepts its header. The packetiser completes an accepted block if the
extension lease closes mid-packet.

The RTL wire test applies source gaps and output stalls, then
compares every byte against the host encoder. C2c and C2a recognise
their own frames separately. A reassembly test interleaves a C2c
packet between every pair of C2a chunks.

The isolated eight-receiver synthesis used 65,129 LUTs, 124 BRAM
tiles and 320 DSPs. Adding those counts to C2a's routed usage leaves
26.5 BRAM tiles before the new transport FIFOs. This is a capacity
estimate. Full-project packing and hold closure remain open.

## Receiver block buffer

Each receiver stages two 128-sample blocks in radio-clock memory.
The writer discards an incomplete block if the epoch, decimation or
expected sample tick changes. Completed blocks enter the async FIFO
only when there is room for the whole block. Its descriptor becomes
visible after the last IQ pair is written. The receiver has no ready
input. If it cannot reserve space, it counts the 128 discarded samples
and advances the stream sequence.

The XSim test runs the sample producer at 62.5 MHz and the packet
bus at 100 MHz. It stalls the bus until one complete block is dropped,
then changes epoch after five samples and verifies that the next epoch
starts at its own timestamp. The two surviving packets match the
host codec byte for byte and report 133 discarded samples in total.

```fish
set -lx VIVADO_ROOT $VIVADO_INSTALL
set out (mktemp -d)
python3 scripts/check_narrowband_block_fifo.py "$out/run"
```

## Bus arbitration

A round-robin arbiter takes complete blocks from the eight queues
on radio 0. It holds the chosen receiver through the packet and
advances the preference when it accepts a block descriptor. With
the lease closed, it finishes the in-flight packet and consumes
complete queued blocks without sending them. A lease-close marker
follows the last block in each radio-to-bus queue. The controller
holds a new lease closed until it consumes all eight markers. It
also waits for a radio acknowledgement before issuing a close,
so a one-cycle lease pulse cannot disappear across the clock
boundary.

The RTL test starts with all eight queues ready, inserts a stock
packet during narrowband traffic and closes the lease during the
second narrowband packet. The stock packet keeps priority at the
boundary, the second packet finishes, and the other queued blocks
are drained. Two fresh sparse queues then resume in round-robin order.


The AMD XPM lease test verifies two closes. The first lease lasts
one bus clock. The second closes while a complete block is still
being copied across from the radio. In both cases the bus waits
for all eight markers. Only the new lease's packet appears after
the second reopen, and its bytes match the host codec.

```fish
set -lx VIVADO_ROOT $VIVADO_INSTALL
set out (mktemp -d)
python3 scripts/check_narrowband_block_fifo.py "$out/run" --lease
```

## Receiver settings

Radio 0 advertises capability bit 15 and ABI minor version 15 when
the project enables C2c. The receiver takes the same pre-DDC sample
and radio tick that feed the spectrum observer. The register
decoder applies a complete configuration only on a valid commit.

For receiver `n`, use UHD byte offset `256 + 16*n`. Write the
phase increment, phase seed, epoch and mode at offsets 0, 4, 8 and
12 from that base. Mode bit 0 enables the receiver. Bits 2:1 select
decimation 28, 56 or 112. Other values and tuning increments that
would cross Nyquist are rejected. The host reads the active epoch
and phase increment at the base address, and reads mode and
dropped-sample count at base plus eight. The helper checks the
capability and readback after each commit.

The RTL tests exercise the real radio user-setting command and
response path. They also check that staged writes stay inactive,
invalid commits leave the current configuration intact and a
commit to one receiver does not change another receiver's mode.

## Board-level wiring

The C2c bank uses radio 0's pre-DDC tap. The C2a and C2c packets
share a round-robin mux at packet boundaries. C0 probes retain
priority over those feature packets, and stock RX retains priority
over the entire extension stream. The C0 pending indicator includes
C2c queue draining during a lease close.

The XSim radio-wrapper test writes the radio settings, feeds ADC
codes through the actual mixer, filter and clock-crossing FIFO,
and compares the emitted packet and aperture timestamp with the
host codec. To repeat it in fish:

```fish
set -lx VIVADO_ROOT $VIVADO_INSTALL
set out (mktemp -d)
python3 scripts/check_narrowband_block_fifo.py "$out/run" --radio
```

Routed timing and board tests
remain pending.

## Host capture

With patched UHD loaded, run from this worktree in fish.

```fish
python3 scripts/b210_narrowband_capture.py narrowband-capture \
    --serial "$serial" --fpga "$image" --expect-build-id "$build_id" \
    --frequency 100000000 --gain 20 --blocks 32 \
    --receiver 0:1000000:56 --receiver 2:-2000000:112
```

Each selected receiver produces its own `receiver-N.iq` and JSON
sidecar. IQ is little-endian signed 16-bit. The 2,048-code scale
refers to the 12-bit ADC component at the mixer input. The sidecar
records the actual RF LO, quantised narrowband offset, output rate,
first aperture tick and cumulative FPGA drop count. A missing
block or tick discontinuity is marked by an index in the saved file.
The tool skips duplicated blocks and preserves the samples on either
side of a gap. It drains the endpoint after closing the lease.

The simulated two-receiver capture checks finite packet counts,
mixed decimations, stale epochs, a duplicate, a dropped block across
sequence and timestamp wraparound, and valid analysis sidecars.

## Vendor GPIF coexistence

The mixed-stream XSim fixture connects both feature FIFOs, the shared
packet arbitration and the vendor GPIF FIFO and packet gate. It checks
two stock packets, eight spectrum chunks and one narrowband packet.
Stock takes priority at the available packet boundaries. The
narrowband packet runs between spectrum chunks, and all 11 packets
match their host-side byte sequences under endpoint stalls.

```fish
set -lx VIVADO_ROOT $VIVADO_INSTALL
set out (mktemp -d)
python3 scripts/check_mixed_gpif.py "$build/fpga" "$out/run"
```

The full-rate XSim test configures all eight receivers for 2 MS/s
each and checks three blocks per receiver. All 24 packets match
their expected IQ, epoch, sequence and aperture timestamp with zero
reported drops. This checks the FPGA radio-to-bus path. Sustained
USB throughput remains a board measurement.

```fish
python3 scripts/check_narrowband_block_fifo.py "$out/all" --all
```

Add `--stock-rate 1000000` to capture stock RX concurrently on the
same UHD handle. In that mode the stock streamer pumps the USB
endpoint and the extension reads only packets already copied by UHD.
The tool writes `stock.iq` and `stock.json` with stock timestamp gaps,
overflow records and timeout counts. Keep those separate from the
C2c receiver drop records.

Add `--retune 0:1500000:56 --retune-after 16` to the example to
change receiver 0 after 16 initial blocks. The old and new epochs
go to separate IQ files. The new epoch gets the requested `--blocks`
count. The other receivers continue recording until each has a
block at or after the first new-epoch timestamp and has met its
requested count.

The capture directory also includes `run.json`. It records requested
and received blocks, sample payload bytes, elapsed receive time and
host process CPU time. Payload throughput excludes CHDR and USB
headers, and the receive timing window excludes setup, metadata
writing and lease draining.

## First board comparison

1. Load the C2a parent image and verify the stock UHD RX stream with
   the same antenna, master clock, gain, analogue bandwidth and
   stimulus that the C2c test will use. Save its capture sidecar.
2. Load C2c and repeat the stock capture with the extension idle.
   Compare the recovered tones, sample counts and overflow records
   with the parent capture.
3. Use fixed tones with offsets that put one known carrier in each
   narrowband receiver's passband. Capture each rate in the examples
   above. Use the sidecar sample rate and RF centre to recover each
   carrier's frequency from the IQ. Compare its relative amplitude
   with the parent and record any unexpected signal in another
   receiver.
4. Run all eight receivers at 2 MS/s for a sustained interval on the
   target host with `--stock-rate` set to the comparison rate. Keep
   `run.json`, the receiver sidecars and concurrent stock RX results. Record stock overflow, narrowband missing blocks
   and duplicates separately. Repeat while retuning one receiver and
   verify that the other seven continue with their existing epochs.
5. If a check fails, reload the C2a parent by serial and rerun the
   stock and spectrum controls under the same conditions. Retain both
   image hashes and all capture settings with the result.

The mock capture tests read the saved IQ with the same gap-aware
spectrum code used by the offline measurement tools.
