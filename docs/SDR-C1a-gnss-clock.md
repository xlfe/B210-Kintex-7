# C1a GNSS-referenced clock measurement

The C1a worktree starts at the routed C0 FPGA candidate `b06d423`.
It preserves the inherited PPS selection policy and uses the stock
UHD B2xx user-register interface.

The board's differential 40 MHz reference feeds the Vivado clock
generator. C1a counts its 100 MHz GPIF/bus output between raw GNSS
PPS edges and reports the fractional error as the inferred 40 MHz
reference error. The radio clock count comes from the existing GNSS
PPS monitor in that clock domain. Both clocks use the same PPS source,
and may share a frequency reference. Their estimates are separate
observations. PPS health indicates cadence, while GNSS lock and
absolute accuracy need independent confirmation on the board.

Capability bit 8 advertises the reference readback. Offset `0x98`
returns the reference generation in the high word and the period in
bus clocks in the low word. Offset `0xA0` returns the same generation
and a health bit at bit zero. The hardware crosses complete records
through a vendor FIFO. The host checks coherence and restarts its
window after a gap or unhealthy read. A timing comparison across
clock domains must account for independent generation counters.

From the C1a worktree in fish:

```fish
python3 scripts/b210_extension.py --serial BOARD_SERIAL --fpga c1a.bin \
    --expect-build-id IMAGE_BUILD_ID --gnss-clock-intervals 20 \
    --gnss-clock-timeout 60 --pps-edge-bound-ns CALIBRATED_EDGE_BOUND_NS
```

Use a known bound for the timing of each PPS edge. The report records
the raw generations and counts, fractional error in ppb, one-second
repeatability, and separate bounds for counting and PPS endpoints.
It returns no estimate when the timeout expires without healthy
contiguous windows. Compare each result with an independent
reference where available. When two boards are available, feed
both from the same tone and compare their corrected readings with
the stated uncertainty.

Offline tests cover GNSS jitter and recovery, the generated vendor
FIFO crossing, host coherency checks, missed generations, and
count-to-ppb conversion. The routed CDC audit and board calibration
remain open.

The routed audit uses the existing FIFO and PPS timing checks with
the `reference` argument. It checks all inherited FIFO paths and
the additional reference readback pointers separately. It also
checks the first-stage exception and timed interstage path for the
new raw PPS input. The bus reset owns the FIFO. After a radio-only
reset the consumer drains old records for 63 radio clocks before
publishing refreshed data. Keeping each reset in its own domain
removes the duplicate reset fan-out flagged by the first routed audit.

```fish
python3 -m pytest -q tests/test_gnss_clock_measure.py
python3 scripts/check_reference_cdc.py "$build/fpga" "$build/reference-cdc"
```
