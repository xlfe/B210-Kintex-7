# C0 extension transport decision

Parent `d03c2e0`, F5 ADC telemetry. This decision defines the
prototype. The transport and the compatibility gates remain open.

| Option | UHD 4.9 and 4.11 behaviour | Timing and throughput | Maintenance |
| --- | --- | --- | --- |
| Dedicated RX stream ID | Stock B2xx registers the radio SIDs when it creates RX streamers. Both versions discard an unregistered SID and log an error. A patched host must register and service the extension on the same USB transport. Leave bulk output disabled unless that host has opened it. | Carry a 64-bit radio timestamp and sequence counter. Bulk capacity shares the FX3 data endpoint with stock RX. | Maintain a small B2xx host patch and an extension decoder. |
| Use the idle radio's RX SID | UHD can allocate that SID to a stock streamer. Alternate data on the SID would then be interpreted as IQ. Channel ownership would need coordination across stream start, stop and reset. | USB bulk capacity, at the cost of a stock RX channel while the extension is active. | Manage channel exclusion and custom decoding. Dual-channel use becomes a special case. |
| Poll F2a readback | Use request-driven register reads. Normal stream IDs and framing stay unchanged. | Good for snapshots and counters. Each read returns at most one 64-bit value and incurs a control round trip. Use a device timestamp in the snapshot. | Reuse the F2a access path. |

Use F2a polling for low-rate diagnostics and a dedicated RX SID for
bulk C2 data. Choose the SID after checking the complete B2xx SID map.
Keep the bulk source disabled at reset, give stock traffic priority at
frame boundaries and bound the maximum extension frame length. Give
the extension a bounded queue with dropped-frame accounting. A stopped
host must neither stall the receive DSP nor leave bulk traffic running
indefinitely. Require explicit activation and a bounded lease. Register
the SID before enabling the source and retain the registration while
draining residual frames on stop.

The stock compatibility target when active is unchanged standard RX
payloads and timestamps at loads within the supported coexistence
envelope. Stock UHD used by itself sees a disabled extension. A stock
binary cannot service an active, unknown SID on a separately opened USB
handle. Test active coexistence through the standard stream API of the
extension-aware UHD build. Measure stock RX throughput and continuity
on the boards before qualifying the envelope.

A 4096-bin spectrum with 32 bits per bin and both average and peak
traces costs 3.28 MB/s of payload at 100 frames/s. Eight narrowband
streams at 250 ksample/s each in SC16 cost 8 MB/s. These are design
examples. Derive the final budget from the configured bin rate and
channel rates, framing and simultaneous stock traffic. For comparison,
SC16 at 56 Msample/s consumes 224 MB/s per channel before framing.
A shared link cannot promise unlimited lossless output with a stalled
host. Distinguish FPGA coverage of each input sample from loss of
reported frames on the link.

## Prototype and validation

Exercise the RX packet mux with a bounded FX3 GPIF sink that consumes
32-bit words. Model complete-packet buffering and endpoint backpressure.
Compare stock frames and timestamps with the parent when the extension
is idle and during mixed traffic. Stall mid-frame, hold the endpoint
full, exercise both stock radios and check that overload drops whole
extension frames and reports gaps. Check packet ordering, header and
timestamp endianness, reset and lease expiry. Report stock latency
under contention, including the residual time of a bulk frame already
in flight. Follow with routed timing and hardware USB measurements
before claiming a throughput limit.

Evidence comes from the pinned UHD `v4.9.0.0` and `v4.11.0.0` sources,
especially `b200_io_impl.cpp` and `recv_packet_demuxer_3000.hpp`. The
FPGA path is the RX mux in `b200_core.v`, followed by the width converter,
async FIFO and whole-packet gate in `fifo64_to_gpif2.v`.

## Packet model results

The prototype uses RX SID `0x000000C0`. The standard RX streams use
`0x000000A0` and `0x000000B0`. The proposed SID also avoids the send
and response SIDs in the reviewed UHD tags. The model emits a CHDR
length and sequence field, the SID, the high and low timestamp words,
and a full 32-bit sequence in the extension payload. Each 32-bit word
uses little-endian order on the USB side.

Run `python3 -m pytest -q tests/test_b210_transport_model.py`. The four
cases cover framing, both stock radios, GPIF sink stalls, overload gaps,
expiry and reset. In the stall case, the first GPIF word of a six-word
extension frame has transferred when the endpoint stops. The pending
stock packet waits five ready cycles after the endpoint resumes.
The model admits one complete packet at a time, so this measures the
residual frame delay in the model. The actual RTL pipeline and USB
endpoint may queue additional frames. Use the RTL bench and board
tests to measure their delay.

This model abstracts the GPIF flags, pin timing and clock crossing.
The RTL prototype, host integration and routed and board checks
remain open.

## RTL arbitration prototype

The arbiter sits after the existing stock RX mux so the two stock
radios retain their arbitration policy. It prefers the stock input
when selecting a packet. Once a beat is presented, the arbiter holds
its selection through stalls and through the final beat. This means a
stock frame that arrives during a stalled extension frame waits until
the extension frame ends.

The RTL bench uses the actual `axi_fifo64_to_fifo32` converter and a
32-bit ready/valid sink. It checks the exact words and last flags of
four packets across stalls before and during the extension packet.
The converter receives `i_tuser = 0` in the current GPIF path, so it
emits both 32-bit halves of the final beat. Extension packets must
therefore have a CHDR length divisible by eight. Both the model and
the RTL test vectors follow that rule.

The arbiter is a standalone prototype. The production RX datapath,
extension packet source and host transport still need integration.

## Diagnostic packet source

The standalone `b210_extension_probe` accepts one 32-bit diagnostic
event into a one-packet slot. It stamps the sequence and takes the
timestamp from the producer. It emits the same six-word CHDR packet
as the model. A busy slot drops an entire new event and increments a
saturating drop counter. The next successful frame exposes the gap in
its sequence number. An event can refill the slot on the same clock
that its predecessor finishes.

The source is disabled at reset. Renew extends the lease and stop
ends it immediately. Both explicit stop and expiry stop admission.
The packet already presented on the ready/valid interface can still
drain. The host must retain the SID registration until this tail
has drained or the endpoint has been reset.

The Icarus source bench checked disabled startup, header and
timestamp words, stable output during a stall, drop accounting,
sequence gaps, expiry, stop and reset. This probe generates diagnostic
traffic for C0. C2 will need packet sources sized for their own
payloads and loss budgets.

## FPGA control wiring

C0 follows the stock RX mux and feeds the existing extra RX FIFO. The
local B2xx control endpoint owns the diagnostic registers. Setting
addresses below are word addresses. UHD uses byte offsets, so multiply
by four when calling `poke32`.

| Setting | Operation |
| --- | --- |
| 56 | Write `0x43305258` to renew the lease for 67,108,864 bus clocks. Write zero to stop. Other values have no effect. |
| 57 | Submit a diagnostic event, using all 32 bits as its payload. Events are admitted only while leased. |
| Core readback index 4 | High 32 bits contain signature `0x43300000`, with active in bit 0 and an exposed packet in bit 1. The low 32 bits count dropped events since bus reset. |

The packet timestamp is a free-running bus-clock count in this
diagnostic source. Receive DSP producers must supply their own radio
timestamps. The exposed flag can clear before the GPIF path has fully
drained, so the host must continue servicing the SID through teardown.

## Combined RTL bench

The combined bench connects the probe and arbiter to the existing
vendor width converter and whole-packet gate. It checks that the gate
holds an incomplete stock frame, that an unleased probe is silent,
and that two stock frames and an extension frame arrive with the
expected words and boundaries across stalls and lease stop. It uses
a word-level endpoint sink and a single bench clock. The asynchronous
GPIF crossing and physical FX3 endpoint remain outside this bench.

Run from the C0 worktree in fish.

```fish
set out (mktemp -d)
set sources (rg --files | string match -r '.*/(?:b210_extension_probe|b210_rx_extension_mux|axi_fifo64_to_fifo32|axi_packet_gate|ram_2port|axi_fifo|axi_fifo_flop2|axi_fifo_flop|axi_fifo_bram|axi_fifo_short)\.v$')
iverilog -g2012 -I(dirname (rg --files -g ram_2port_impl.vh)) \
    -s b210_c0_transport_tb -o "$out/sim" $sources tests/rtl/b210_c0_transport_tb.sv
and vvp "$out/sim"
```

## Host diagnostic client

With the C0 image loaded and the patched UHD library and Python
module in use, run the idle probe on a device selected by serial.

```fish
python3 scripts/b210_c0_probe.py --device-args 'serial=YOUR_SERIAL'
```

The probe submits a random 32-bit token, checks the returned payload,
and reports the packet sequence, bus timestamp and FPGA drop count.
It stops the lease on both success and error. To run alongside stock
RX, construct `DiagnosticStream` with the same `MultiUSRP` instance
that owns the RX streamer. Call `renew()` before the lease expires
and read the copied queue with `poll()`. Keep the normal RX receive
loop running. `poll(pump_idle=True)` is reserved for the idle case
because it takes a USB read itself.

The client passed mock tests for idle polling, active queue reads and
lease cleanup on decode failure. It has not run against the patched
UHD build or a device. The UHD patch and its build are still open.

## Vendor GPIF FIFO simulation

The XSim variant of the combined bench replaces the single-clock
converter and gate with the real `fifo64_to_gpif2` RTL and generated
vendor BRAM FIFO. It uses the board RX FIFO size and packet gate MTU
(`FIFO_SIZE=14`, `MTU=12`), 100 MHz input and approximately 71.43 MHz
output clocks. The same 12-word scoreboard passed with sink stalls
and stop after admission. This exercises the clock crossing and
packet framing. The sink still models the endpoint as ready/valid.

Run with the generated FIFO netlists from the C0 Vivado project.

```fish
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_c0_gpif.py "$build/fpga" "$build/c0-gpif"
```

## Board coexistence matrix

Use one board and one fixed RX stimulus. Keep the serial, FX3 image,
RX rate, clock, channel mapping, gain, tuning, bandwidth, sample
format and USB settings fixed. Record the UHD version and raw FPGA
hash for every run. Exercise each configuration with radio 0, radio 1
and both radios, including a timed stream start.

| Run | Image and UHD | Traffic |
| --- | --- | --- |
| Control | F5 with stock UHD 4.9, then stock 4.11 | Stock RX only |
| Default | C0 with stock UHD 4.9, then stock 4.11 | Stock RX only, from a fresh FPGA reset |
| Patched default | C0 with extension-aware UHD 4.11 | Stock RX only, no lease |
| Active | C0 with extension-aware UHD 4.11 | Stock RX and C0 probe traffic on the same device handle |
| Stop and recover | Same as active | Stop or let the lease expire while RX continues. Drain the copied diagnostic queue, then renew and verify that a fresh event arrives. |

Start at a rate with ample link headroom, then sweep the rates
through the intended coexistence range. Record sample counts,
timestamp continuity, UHD errors, overflows, FPGA diagnostic drops,
and sequence gaps observed by the host. Check that the stock
stream's first timestamp follows its scheduled start and that its
segments remain contiguous. With an F2b pattern, compare bypass and
active IQ byte for byte after aligning the stream timestamps. With
an RF source, compare spectrum and rate measurements under fixed
conditions. Use a separate USB trace if a stock stream discontinuity
or unexpected SID needs diagnosis.

Confirm that an unpatched host emits no unknown-SID warnings with the
extension at its reset default. Run active coexistence through the
standard RX API in the patched process. The diagnostic source is a
small control-driven probe. Its measured throughput cannot qualify
the bulk payload rates required by C2.

For rollback, stop RX and the extension lease, close the device,
and load the archived F5 image. Confirm the F5 build ID on the new
UHD handle and repeat the stock control run.
