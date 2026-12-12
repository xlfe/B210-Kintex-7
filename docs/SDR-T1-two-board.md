# T1 two-board bench harness

This host-only worktree uses the F0a release control on both boards.
It adds a stimulus generator, an explicitly armed UHD transmit command
and optional scheduled receive starts to the existing IQ recorder.
Board A captures. Board B generates a reproducible relative stimulus.

## Prepare offline

Create a file called `tone.json`:

```json
{
  "kind": "tone",
  "sample_count": 1000000,
  "sample_rate_hz": 1000000,
  "amplitude_fs": 0.25,
  "offsets_hz": [100000]
}
```

```fish
python3 scripts/bench_stimulus.py prepare tone.json tone
```

Use two signed offsets for a linear `sweep`, or one or more offsets
for `multitone`. The requested multitone amplitude is a peak bound
for the sum. For `burst`, use one offset and provide
`burst_start_sample` and `burst_sample_count`. The output has complex
little-endian float32 samples and a JSON sidecar with parameters and
hashes. The generator preserves phase across output chunks.

## Board gate

Use the same UHD and FX3 firmware on both units. Verify the v1.0 FPGA
image hash before either run. Record the test connection, calculated
attenuation, both serials and the FX3 hashes. Only arm TX with a
terminated bench setup and the correct rated attenuation between the
boards. Choose the lowest suitable TX gain for the first run.

In the Nix shell, expose the UHD Python bindings as described in
[PLAN.md](../PLAN.md#measurements-after-the-hardware-arrives). Then start
the receiver on board A before arming board B:

```fish
env PYTHONPATH="$uhd_lib/$python_dir/site-packages" python3 scripts/capture_iq.py     rx-a --serial SERIAL_A --fpga usrp_b210_fpga.bin --stimulus-id tone-run-1     --samples 10000000 --rate 1000000 --frequency 1000000000 --gain 10 --bandwidth 1000000
```

```fish
env PYTHONPATH="$uhd_lib/$python_dir/site-packages" python3 scripts/bench_stimulus.py transmit     tone tx-b --serial SERIAL_B --fpga usrp_b210_fpga.bin     --frequency 1000000000 --gain 0 --arm
```

Keep the preparation, transmit and receive sidecars together. TX
reports the count UHD accepted from the host. Confirm actual RF output
from the board A capture. Repeat with the roles reversed to measure
board-to-board variation. This setup gives relative measurements.
Use an independent calibrated reference for absolute results.

Where both boards accept common 10 MHz and PPS, select
`--clock external --time-source external` on both. Synchronise and
verify device time against the common PPS before supplying
`--start-time`. The receiver records the device time of the first
stored sample in sample-rate ticks. Give RX an earlier start than
TX if the test requires observing the leading edge. The scheduled
commands alone do not align the device-time epochs.

The offline tests use simulated UHD devices. They verify the RF-arm
gate, partial TX writes, single scheduled start, end of burst and
scheduled RX metadata. No board test has been run.
