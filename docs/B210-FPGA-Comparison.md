# B210 Kintex-7 and Ettus B210 FPGA comparison

The Kintex-7 board offers more FPGA headroom for custom DSP. The available
evidence does not show higher RF performance or more reliable streaming.
For stock UHD use, particularly timed or dual-channel work, the Ettus B210
is the lower-risk choice. Its FPGA and hardware are the reference design.
This is an integration judgement. No side-by-side board measurements were
made.

## Scope and provenance

The Kintex project is from release `v1.0`, commit
`91db5193cccdf1c4ba32bd3882d262e35b350ca2`. The primary Ettus baseline is
UHD `v4.9.0.0`, commit `006d7f7646fb66f2ae635cb44ef6442a6ad4fba7`.
The older standalone FPGA checkout at `9647d3ca2d6b3d7c224f5617919960e679820ea5`
agrees with the UHD baseline on the three original B210 top-level RTL
files and the original clock, FIFO configuration and halfband netlist
files checked. Its build Makefiles differ.

Of 89 imported files compared by relative path, 85 match UHD after
CRLF-to-LF normalisation. The four with substantive differences are
`b200.v`, `b200_core.v`, `b200_io.v` and `lib/control/reset_sync.v`.
The vendor project also has board-specific constraints, PPS logic and
generated IP configuration. [Source provenance](../NOTICE.md) ·
[Ettus B210 source](../upstream/uhd/fpga/usrp3/top/b200)

## Implementation differences

| Area | Ettus B210 and Kintex-7 comparison |
| --- | --- |
| FPGA and build | Ettus uses ISE/XST for the Spartan-6 XC6SLX150-FGG484-3. The port uses Vivado and XDC for `xc7k325tffg676-2`. It replaces the Spartan-6 DCM with a 7-series MMCM. The 40 MHz reference and 100 MHz GPIF clock remain. |
| UHD and USB | The port retains the `ACE0BA5E` signature, FPGA compatibility version 16.0, the core register map and FX3 GPIF protocol. The RX and TX data FIFO depth exponents increase from 13 to 14. Control FIFO depths are unchanged. |
| AD9361 interface | The port adapts Ettus's E310 CMOS I/O. It uses full-rate DDR capture and transmit logic with a selectable divide-by-two radio clock for MIMO. RX frame handling and TX channel staging differ from Ettus's B210. SISO TX chooses a whole complex sample, where the original RTL selects I and Q independently. |
| DSP and generated IP | The two radios select Ettus's 7-series DSP branches, whose pre-adder arithmetic can differ from the Spartan-6 branches. The port uses newer Clocking Wizard and FIFO Generator IP. The RX halfband filters use converted DSP48E1 EDIF netlists. Vivado read both EDIF files during the verified build. Sample-level equivalence has yet to be tested. |
| Board controls | The port removes the GPS UART, debug outputs and legacy FX3 SPI pins. It adds board LEDs and an ODDR-driven FX3 clock. The published schematic labels the FPGA FBG676I while the project targets FFG676. AMD's BSDL pin maps and IDCODE agree, but its IBIS package models differ. The fitted package was not inspected. |

[Ettus build target](../upstream/uhd/fpga/usrp3/top/b200/Makefile) ·
[Kintex Vivado project](../fpga/B210_Project_Firmwire.xpr) ·
[Ettus E310 interface](../upstream/uhd/fpga/usrp3/top/e31x/e310_io.v) ·
[Board schematic](../hardware/B210-Kintex-7_Schematic.pdf)

## Defects and verification gaps

**PPS arbitration contradicts the guide.** An external rising edge can select
external PPS while the onboard GPS is still producing pulses. GPS wins only
when both edges are detected in the same FPGA cycle. For example, an external
edge after a GPS edge can change the selection before the next GPS edge.
The selector has no GPS-lock qualification, missing-pulse timeout or
hysteresis. Both the UHD external and GPSDO PPS inputs receive its output.
The mux samples the raw asynchronous input, and edge detection uses the
first sampling stage. The arbitration defect follows from the RTL.
Missed, extra or shortened pulses on physical hardware are unverified.
[PPS selector](../fpga/top/b200/pps_switch.v) ·
[Edge detector](../fpga/top/b200/edge_detect.v) ·
[Quick Start Guide](Quick-Start-Guide.md)

**The GPIO voltage comment is wrong for the published port.** The local
top-level comment still says 3.3 V. The XDC sets `fp_gpio[0:7]` to LVCMOS18
and the schematic wires the FPGA GPIO nets directly to JP5. The XDC and
schematic support 1.8 V signalling for these pins. Ettus's original GPIO
constraints specify 3.3 V. [Kintex constraints](../fpga/top/b200/b210.xdc) ·
[Ettus GPIO constraints](../upstream/uhd/fpga/usrp3/top/b200/gpio.ucf)

**Timing coverage is incomplete.** The two routed reports each list 256
unclocked register or latch pins and 128 unconstrained internal endpoints.
They also list 64 inputs and 92 outputs without explicit delays, plus one
output clock in the output-delay check. The 256 pins trace to both radios'
SC12 converter state-register clock roots. The exact-match build ignored IOB
constraints on the GPIF data pins and warned on five GPIF controls.

The 2024.1 methodology report flags the port's BUFR-to-BUFGCTRL clock
cascade and 40 overridden datapath-only timing exceptions. It also warns
about the inherited clock-ready logic driving an asynchronous reset.
Positive slack applies to the paths covered by active constraints.
These findings establish gaps in the timing checks. Hardware errors,
throughput loss and sample corruption remain unverified.

The timing and methodology reports are retained under the local
`.Xil/rebuild-v1.0.MUmwiV/` build directory. The checks and archived
bitstreams are indexed in [VERIFY.md](../VERIFY.md).

## Performance and quality

Both products use an AD9361 and USB 3.0 and specify up to 56 MHz of
analogue bandwidth. The Kintex device has more fabric and DSP capacity,
which makes it the better candidate for adding FPGA processing. Its larger
data buffers can absorb longer bursts. Sustained host throughput still
depends on the FX3, USB link, host and configured sample format.

The comparison does not establish a winner for sensitivity, noise figure,
dynamic range, image rejection or clock quality. These depend on board
implementation and calibration as well as the transceiver. The clearest
validation targets are sustained dual-channel streaming, channel ordering,
timed bursts and PPS behaviour with both sources active.
[Kintex board specifications](../README.md) ·
[Ettus B200/B210 manual source](../upstream/uhd/host/docs/usrp_b200.dox)

The 2024.1 rebuild matched the vendor's Kintex-7 release image byte for byte.
That establishes release reproduction. It provides no measurement of RF
quality or sample-level equivalence to the original Ettus bitstream.
[Reproduction record](../VERIFY.md)
