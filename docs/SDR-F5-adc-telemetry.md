# F5 raw ADC telemetry

Per-radio telemetry observes the signed 12-bit AD9361 converter codes
at the input of the radio logic, before TX loopback, the test-pattern
mux and the DDC. The monitor has no outputs to the sample path and
starts disabled. Each enabled radio counts one input word per radio
clock, including when an RX streamer is idle. In single-channel codec
mode the board logic mirrors the converter word to both radio lanes.
Use dual-channel mode to measure independent inputs.

Each lane reports the largest absolute code and counts both rail codes,
−2048 and +2047. A magnitude of 2048 is valid. The rail counters
and sample counter saturate at `0xffffffff`. Sticky rail flags persist
until clear or reset. A rail count is a digital observation at this
tap. Checking analogue linearity still requires a level sweep.

No XADC temperature telemetry appears in the inspected FPGA image or
stock B2xx sensor path. The board test can record a separately exposed
FPGA temperature with its source, if available.

## Extension ABI 1.4

Capability bit 4 advertises the monitor. Write to UHD byte offset
`0x68` on the radio to be measured.

| Value | Operation |
| ---: | --- |
| 0 | Stop accumulation and retain live statistics |
| 1 | Start or resume accumulation |
| 2 | Clear live statistics and invalidate the last snapshot. Preserve enable. |
| 3 | Copy the live counters, peaks and flags into the snapshot bank |

A snapshot captures statistics through the preceding radio clock.
Accumulation can continue while software reads the snapshot. The
generation advances on each snapshot and wraps at 32 bits. The host
checks it before and after the multiword read and rejects inconsistent
snapshots.

| Read offset | Layout |
| --- | --- |
| 0x68 | Generation in bits 63–32. Live enable bit 0, snapshot valid bit 1. Snapshot sticky I and Q bits 2 and 3, I and Q counter saturation bits 4 and 5, sample counter saturation bit 6. |
| 0x70 | Snapshot Q rail count in bits 63–32 and I rail count in bits 31–0 |
| 0x78 | Snapshot sample count in bits 63–32, Q peak in bits 23–12 and I peak in bits 11–0 |

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga f5.bin \
    --expect-build-id IMAGE_BUILD_ID --channel 0 --adc-telemetry --adc-monitor on
```

Use the client functions on the same UHD handle as the stream for the
board sweep. Open a new session only when its default device
configuration is suitable for the experiment.

## Acceptance and board validation

Require positive routed setup and hold slack, zero failing endpoints,
identical placed I/O and retained PPS and FIFO coverage. Investigate
critical CDC changes. The tap, counters and readback operate in the
radio clock domain. Commands and replies use the existing UHD control
and response FIFOs.

Verify signed extrema, adjacent codes, sticky and saturated states,
enable, stop, clear, snapshot consistency, radio isolation, and
unaltered ADC and loopback sample paths. Rerun the portable suite and
the XSim DSP and FIFO regressions.

Use the same UHD, FX3 and FPGA settings as the parent. With a known
input signal and safe attenuation, sweep input level at fixed receive
gain. Per point, clear the monitor, record the observation interval,
snapshot both radios and capture host IQ. Compare how peak code and
rail counts change with level and gain. Preserve the raw converter
count and host IQ as separate observations. The DDC output depends
on scaling, mixing and filtering. Roll back using the verified F4c
image hash.

### Capture ADC and host IQ together

Run the existing capture tool with `--expect-adc-build-id` set to
the F5 build ID. It checks the running image before applying settings,
then clears and enables the monitor on the same UHD handle as the
stream. After stopping the stream it freezes the monitor and writes
the snapshot and bracketing monotonic times to `capture.json`.
The ADC interval includes stream start and stop transactions. Repeat
the command with a new output directory and stimulus ID for each
level in the sweep.

```fish
python3 scripts/capture_iq.py capture-level-01 --fpga f5.bin \
    --serial BOARD_SERIAL --stimulus-id level-01 --expect-adc-build-id IMAGE_BUILD_ID \
    --channel 0 --samples 1000000 --rate RX_RATE --frequency CENTER_HZ \
    --gain GAIN_DB --bandwidth BANDWIDTH_HZ
```

The CDC bench uses the vendor command and response FIFOs and the
stock radio control processor. It sends enable, snapshot and clear
commands in the bus domain and verifies the replies at two bus/radio
clock ratios. Run it with the generated FIFO netlists from the Vivado
build.

```fish
set -lx VIVADO_ROOT $VIVADO_INSTALL
python3 scripts/check_adc_cdc.py "$build/fpga" "$build/adc-cdc"
```

## Rebuild and audit

Run from the F5 worktree in the Nix shell.

```fish
set repo "$PWD"
set source_commit 8c3173a5ebceed129a5a6cead534515fb559ba34
mkdir -p .Xil
set build (mktemp -d "$repo/.Xil/f5.XXXXXX")
set -lx VIVADO_ROOT $VIVADO_INSTALL
git archive "$source_commit" fpga | tar -x -C "$build"
cd "$build"
"$repo/scripts/vivado-sandbox" -mode batch \
    -source "$repo/scripts/rebuild-control-2026.tcl" -tclargs 8c3173a5ebceed12
sha256sum b200.bin
set routed "$build/fpga/B210_Project_Firmwire.runs/impl_1/b200_routed.dcp"
for audit in report-f4b-pps report-f3a-crossings report-vendor-cdc
    mkdir "$build/$audit"
    cd "$build/$audit"
    "$repo/scripts/vivado-sandbox" -mode batch -source "$repo/scripts/$audit.tcl" -tclargs "$routed"
end
cd "$repo"
```

Compare the decompressed image hash with the
[F5 sidecar](../bitstreams/b210-f5-vivado-2026.2.md).
Use the [F4c image](../bitstreams/b210-f4c-vivado-2026.2.bin.gz)
to roll back, and verify its hash and running build ID. Verify the
GNSS input wiring and voltage as in [F4a](SDR-F4a-gnss-uart.md)
before selecting either image on an unknown board.
