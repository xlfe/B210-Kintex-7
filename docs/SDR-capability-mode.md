# Capability mode

Capability mode lets the FPGA reduce the data, so the host never needs
the full-rate IQ stream. It adds a configurable spectrum on both radios
and eight narrowband lanes with mixed rates. All of it travels over the
C0 extension stream, beside the stock UHD streams.

## Narrowband lanes

Each lane has its own tuning, rate and filter profile. Slot ceilings
are fixed in this image. Rates can change at run time within them.

| Slots | Allowed rates, kS/s |
| --- | --- |
| 0, 4 | 2,000, 1,000, 500, 250, 200, 100, 50 |
| 1, 5 | 250, 200, 100, 50 |
| 2, 3, 6, 7 | 50 |

- Every combination fits the 4.7 MS/s aggregate budget.
- Each lane runs a tuned mixer, a coarse CIC and halfband cascade, and
  a share of a time-multiplexed fine FIR engine, at a 224 MHz
  processing clock.
- Changes to tuning, rate or filter profile take effect at a window
  boundary and start a new epoch on that lane only. The other lanes
  continue undisturbed.
- Readback reports the applied epoch, tuning word, rate and profile.

## Lane aggregation

All active lanes share one packet per 80 µs window (4,480 radio ticks
at 56 MHz).

- Each packet has a 16-byte CHDR wrapper, a 32-byte aggregate header
  (window tick, packet sequence, cohort and present bitmaps, part
  number and count, format version) and a 24-byte descriptor per lane
  (sequence, epoch, first sample tick, drop count, sample count, lane
  ID, flags).
- Each lane adds the samples that fall in the window at its own rate.
- A window that would exceed 8,176 bytes is split on lane boundaries,
  with the same window ID in each part.
- The packet bridge holds 73 sealed windows, about 5.8 ms, so host
  pauses of several milliseconds cause no loss.

At the default mix this is 12,500 packets/s and about 22 MB/s,
against 224 MB/s for full-rate SC16 IQ.

## Spectrum

Each radio has a windowed FFT of 512 to 4,096 points on two shared
banks, with averaging, mean or peak hold, and 8- or 16-bit dB output.

- A zoom mode mixes and decimates a band before the FFT, for finer
  resolution.
- Settings change at a frame boundary.
- The released configuration uses 4,096 bins over 56 MHz, 16 averages,
  a Hann window, 16-bit values and peak hold off, at 25 reports/s per
  radio. Other settings work but are not qualified.

## Fixes in the same commit

- **GPIF clock phase.** The forwarded FX3 interface clock is set to
  the centre of its measured timing window. The vendor's phase sat at
  one edge, which corrupted data bit 6 (and occasionally bit 3) on
  both test boards, badly on one of them.
- **SC12 packer.** The second sample in each 64-bit word clipped
  positive overflow to +1,023 instead of +2,047. The same code is in
  Ettus UHD's FPGA tree.
- **FPGA DNA readback.** Each FPGA's factory-unique ID is readable,
  because these boards can share a USB serial number.
- **Original narrowband lanes removed.** They broke a direct UHD start
  at 56 MHz. The new lanes do not.

## Host software

Spectrum and lanes need the patched UHD in this release, which exposes
the C0 stream as `/mboards/0/kintex_c0`. Stock UHD still runs the
standard receive chains with this image.
