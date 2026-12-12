# S1 spectrum signal detection reference

The first offline acceptance case uses a three-bin signal at +8 dB
per bin relative to noise, in C2a-sized frames. Over 1,000 synthetic
noise-only frames and 1,000 signal-present frames, require at least
95% detection and at most 1% false-positive frames. The fixture
uses 32 independent exponential power averages per bin. This
defines the initial experiment. It does not establish the performance
of the physical receiver or a threshold for all signal widths.

Estimate the noise floor using the median within the central
84% of the sampled span. Start a candidate at 6 dB above the
median and keep its active bins until they fall below 3 dB.
Require two adjacent bins. Associate detections across consecutive
reports by spectral overlap. A flagged frame or sequence, tag or
timestamp discontinuity starts a new tracking interval.

Use the actual C2a RF LO. Estimate centre by weighting each active
bin by its power above the noise floor. Report the span in FFT
bins and peak-to-noise ratio. Timing refers to the first frame in
the averaged report, with resolution limited by the report duration.

The deterministic test detected 1,000 out of 1,000 labelled
signal frames and flagged zero out of 1,000 noise-only frames.
The inherited GPIF packet recording also passes the input check.
Its two ADC-flagged reports are rejected. Live RF false alarms,
detection rates and timing remain board measurements.

Replay a saved C2a capture in fish.

```fish
python3 scripts/spectrum_detector.py capture.json detections.json
```

Each output frame lists active tracks with their first tick,
current tick, report duration, estimated centre, bin span and
peak-to-noise ratio. Tracks remain distinct across tuning,
capture gaps and invalid reports. Live RF validation still requires the patched host build and hardware.


## Live report mode

With the patched UHD library loaded, run the existing spectrum capture
command in fish with `--detect-live`.

```fish
python3 scripts/b210_spectrum.py detections.jsonl --detect-live \
    --serial "$serial" --fpga "$image" --expect-build-id "$build_id" \
    --frequency 100000000 --gain 20 --count 500 --timeout 20
```

The first JSON line records the capture settings and actual RF LO.
Each completed spectrum report produces one flushed detection line.
The last line records successful completion and the received report
count. The live mode retains the current tracker state without
keeping previous FFT reports in memory. The normal capture mode still
saves raw spectra for later replay.
