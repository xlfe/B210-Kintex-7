# C2b survey preparation

The offline replay uses the C2a capture format. Live survey capture
awaits the patched UHD build and physical USB checks. The model plans
overlapping tunes, uses the actual RF LO for each tag, drops
reports before a caller-supplied measured settle deadline, and
combines the overlap in linear power units. At each tune, it
weights each report by its FFT frame count. It preserves gaps
and peak hold. The time guard uses unsigned radio-clock
arithmetic across wraparound. The model makes no assumption
about actual tuner settling time.

The synthetic test suite checks the overlap frequency and
amplitude, dropped tags and flagged reports, a 64-bit tick
wraparound, and coverage of the 70 MHz to 6 GHz planning range.
Run `python3 -m pytest -q tests/test_survey_reference.py tests/test_replay_survey.py tests/test_c2a_survey_pipeline.py` from the worktree.

The survey loop accepts separate tune and report callbacks. It
records the requested centre, RF LO readback and first stable
device tick for each tag. The mock test exercises two tune steps
and crosses the unsigned tag boundary.

Replay saved C2a capture JSON files without UHD or hardware.

```fish
python3 scripts/replay_survey.py sweep.json stitched.csv
```

The manifest gives the output grid and the measured settling tick
for each capture. Capture paths are relative to the manifest.

```json
{
  "low_hz": 100000000,
  "high_hz": 200000000,
  "points": 2001,
  "captures": [
    {"path": "tune-01.json", "first_stable_tick": 140000000},
    {"path": "tune-02.json", "first_stable_tick": 193000000}
  ]
}
```

The numeric ticks above describe a synthetic example. Use measured
device ticks for real captures. The CSV marks uncovered frequencies
and preserves mean and peak in linear power units.

The settling estimator uses measured RF frequency over successive
radio-timed windows. It rejects a brief entry into tolerance and
returns the first tick of the final stable run when the run is
long enough. Its tolerance and minimum window count are supplied
by the caller. The actual board measurements remain pending.

The integration test uses the inherited C2a collector, wire
codec and simulated transport. It covers stale tags, settling gates
and lease cleanup over two mock tunes with different RF LO readbacks.

## Live survey candidate

Measure the post-tune settling guard with a known RF source before
running a live survey. Set `settling_ticks` to the conservative measured
guard for the receiver settings and span you will use. The host applies
that guard to the device timestamp read immediately after each tune,
then counts only complete tagged reports whose first sample reaches the
settled interval.

With patched UHD loaded and stock RX idle, run from this worktree in fish.

```fish
python3 scripts/b210_survey.py survey --serial "$serial" --fpga "$image" \
    --expect-build-id "$build_id" --low 70000000 --high 6000000000 \
    --points 120001 --gain 20 --settling-ticks "$settling_ticks"
```

The output contains each tune's capture JSON, a replay manifest and a
stitched CSV. Each capture records the requested frequency, actual RF LO,
post-tune tick and settling cutoff. The simulation exercises tick
wraparound and confirms that early reports do not consume the capture
count. Patched UHD compilation and board tests remain pending.
