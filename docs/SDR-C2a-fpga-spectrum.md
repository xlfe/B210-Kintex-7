# C2a passive pre-DDC spectrum

The capability track starts here from C1b `564dbcd` and inherits
the C0 extension transport. The first implementation target
uses a continuous 1,024-point windowed FFT per monitored radio.
At 56 MS/s this gives 54.6875 kHz bin spacing. A frame carries
the radio tick of its first ADC sample and a host-assigned tune
and gain tag. Aggregation restarts after a tag change or a gap.

The fixed-point reference uses signed 12-bit ADC codes, a
six-bit input expansion, a periodic Q16 Hamming window and
signed 19-bit complex butterflies. Each radix-2 stage divides
by two, rounds ties to even and checks saturation. The output
uses natural FFT bin order. Power is the squared magnitude
of the final codes. The model tracks ADC rail hits separately
from arithmetic overflow.

Each report averages a power-of-two number of contiguous
frames and retains the highest power per bin in that group.
A single full-scale sample at a frame boundary remains
visible in peak hold. At 512 frames per report the nominal
rate is about 107 reports/s. Two 64-bit values per bin
use about 1.75 MB/s per monitored radio before framing.
Transport buffering can absorb bounded stalls. Host
backpressure must never stop the stock sample path.
Count dropped reports at the extension boundary.

## Buffered FFT and aggregation

The RTL accepts one complex sample per clock. Its ten radix-2
stages take 512 clocks to issue each 1,024-bin frame into their
butterfly pipeline. Each stage has two frame banks on either
side of the butterfly. The stage bit selects the operand half
within each bank, so every half uses a single-port synchronous
RAM. The first stage stores windowed data in bit-reversed order.
Subsequent stages read and write natural-order indices.

The analyser carries first-sample ticks, tune tags and rail
status through the FFT. It checks the buffer schedule and
groups power bins into reports without backpressure. A passive tap now takes the same 12-bit codes presented to the
DDC, including the F2b pattern when selected. The report buffer
reserves space at the first bin and publishes its descriptor
after the last bin. See the [routed candidate and build evidence](../bitstreams/b210-c2a-vivado-2026.2.md).

The Icarus suite verifies every bin of 20 full-size FFT frames
with contiguous stretches and controlled gaps. It also checks
small frames, four-frame aggregation at both FFT sizes, and
512-frame accumulation at the smaller size. The checks cover
output cycle spacing, mean and peak, natural bin order and
metadata. The isolated 1,024-bin analyser with the 512-frame
accumulator synthesised for Kintex-7 using 6,054 LUTs,
87.5 BRAM tiles and 44 DSPs. These are pre-route figures.

Run the model and RTL checks in fish.

```fish
python3 -m pytest -q tests/test_spectrum_reference.py tests/test_spectrum_butterfly.py tests/test_spectrum_fft_rtl.py
```

For an isolated synthesis in fish, generate the memories and
pass the repository path and coefficient directory to Vivado.

```fish
set repo "$PWD"
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/spectrum_coefficients.py "$out/coefficients"
cd "$out"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/synth-spectrum-core.tcl" -tclargs "$repo" "$out/coefficients"
cd "$repo"
```

## Report framing

Each spectrum report occupies eight CHDR packets on the C0
extension SID. Each carries 128 mean and peak bin pairs and
the same frame tick, channel, report sequence, tune tag,
average length, status bits and cumulative dropped-report
count. The C0 packet sequence remains distinct from the
per-radio report sequence. Each bin field occupies 64 bits
on the wire and holds a 38-bit unsigned value. The FFT
arithmetic overflow and ADC rail flags use bits zero and one.

The host reassembler allows packets from both radios and C0
probe packets to interleave. It discards an incomplete report
after a missing chunk or mismatched metadata. Python protocol
tests cover fragmentation, sequence wraparound, independent
radios, recovery and malformed frames. The FPGA packetiser and asynchronous queue passed standalone
checks. The source reserves room for a complete report and
publishes its descriptor after the final bin. The XPM
programmable-full threshold leaves eight entries of margin for
flag latency. When reservation fails, the queue counts a
whole-report drop and leaves the FFT free to continue. A report
already accepted before lease stop can complete.

At 62.5 MHz producer and 100 MHz bus clocks, the XSim queue
bench delivered 16 packets and counted one pressure drop. It
also passed the stock-priority arbiter test with two stock
packets and stalls on the shared output. The emitted spectrum
packets match the host wire encoder byte for byte. The bus
arbiter rotates between complete reports and clears reports
queued across lease stop. The bench verifies that this cleanup
does not expose queued data or interrupt the in-flight report.
The UHD property-tree integration and physical USB tests remain open.

```fish
python3 -m pytest -q tests/test_spectrum_packetiser.py tests/test_spectrum_transport.py
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_spectrum_report_fifo.py "$out/run"
```


## FPGA controls

Capability bit 14 identifies the spectrum tap. These user
register offsets are bytes on the UHD user settings interface.

| Offset | Operation |
| --- | --- |
| 208 | Write the 32-bit tune and gain tag. The FFT captures it at the first sample of a frame. |
| 216 | Write zero to disable or one to request spectrum reports. The C0 lease must also be active. |
| 208 read | Bits 63:32 return the tag. Bits 2:0 return schedule fault, enabled and requested. |
| 216 read | Low 32 bits count reports dropped before admission. |

Use a fresh tag for each tune epoch. Keep captures under that
tag out of the survey until the tuner has settled. The stock
RX path retains packet priority at packet boundaries.

## Linux capture

Use the C0-patched UHD 4.11 Python module. The [C0 patch](../patches/uhd-4.11-c0.patch)
applies cleanly to the upstream `v4.11.0.0` tag at
`0d7ed3b1a4e301032b0c6b04799d7631c5098528`. The pinned
submodule's default commit has different Python binding code.
The patched library build still requires CMake and Boost headers
in the sandbox. Test coverage here uses simulated UHD properties.

From the C2a worktree in fish, use the running image and its
build ID. The tool sets the radio clock to 56 MHz and records the
active settings, tune tag, device tick, mean and peak bins,
and loss and status metadata.

```fish
python3 scripts/b210_spectrum.py spectrum.json \
    --serial "$serial" --fpga "$image" --expect-build-id "$build_id" \
    --channel 0 --frequency 100000000 --gain 20 --count 20
```

The CLI assumes stock RX is idle on the handle it owns. A host
application that is already receiving stock IQ on the same handle
must poll with `pump_idle=False`. Stop the radio request before
closing the lease. Keep servicing the extension stream until the
FPGA pending status clears.


The C2a centre is the RF LO readback before DDC tuning. The
capture also records the DDC centre and DSP offset separately.
Plot mean and peak per-bin levels relative to a full-scale
complex tone, with the Hamming coherent gain applied.

```fish
python3 scripts/plot_spectrum.py spectrum.json spectrum.png
```

Run the combined report bench through the generated vendor
GPIF FIFO and whole-packet gate with the C2a build copy.

```fish
set out (mktemp -d)
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_spectrum_report_fifo.py "$out/run" --project "$build/fpga"
```

The endpoint model received 16 complete 2,096-byte spectrum
packets and two stock frames at the expected boundaries.
The separate two-radio fixture verified that the shared
packetiser keeps reports intact and preserves channel identity.
