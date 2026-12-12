# B210-Kintex7-SWAAR release swaar-1.0

Released 12 December 2026. Receive only. Linux. Qualified on two
production B210 Kintex-7 boards with a desktop Linux host on USB 3.

## Images

| File | Use | Source |
| --- | --- | --- |
| `b210-kintex7-swaar-capability-ca08000000000006.bin` | Capability mode: FPGA spectrum and eight mixed-rate narrowband lanes, with ordinary RX off or at a low rate | Branch `B210-Kintex7-SWAAR`, [release/mixed-n8](mixed-n8/README.md) |
| `b210-kintex7-swaar-wideband-5c12000000000021.bin` | Standard full-rate IQ with stock UHD, with all fixes and no capability mode | Branch `B210-Kintex7-SWAAR-wideband`, `release/lane-free-sc12` |

SHA-256 checksums are in [SHA256SUMS.txt](SHA256SUMS.txt). Both
images were reproduced byte for byte from their source.

Install either image by copying it to UHD's images folder as
`usrp_b210_fpga.bin`, for example
`/usr/share/uhd/images/usrp_b210_fpga.bin`, or point
`UHD_IMAGES_DIR` at a folder that contains it. Load one image at a
time.

## Host software

- **Wideband image:** stock UHD 4.9 or 4.11.
- **Capability image:** the patched UHD in the `uhd` submodule
  (UHD 4.11.0.0 plus two commits that expose the C0 stream), and the
  tools in [host/](../host/README.md). Stock UHD still runs the
  standard receive chains with this image.

## Qualified operating points

**Capability image**

- Eight lanes in fixed slots: slots 0 and 4 up to 2 MS/s, slots 1 and
  5 up to 250 kS/s, slots 2, 3, 6 and 7 at 50 kS/s.
- Spectrum on both radios: 4,096 bins over 56 MHz, 16 averages, Hann
  window, 16-bit values, peak hold off, 25 reports/s per radio.
- Ordinary RX off, or 1 MS/s SC16 on one channel.
- 56 MHz master clock, 512 receive frames.

**Wideband image**

- 56 MS/s SC12 on one channel, 512 receive frames, on a quiet host
  (no builds, heavy CPU work or bulk I/O).

Other UHD-advertised rates use the same receive path and were sampled
at their boundaries, but are not individually qualified.

## Continuity standard

A window passes with zero timestamp gaps, overruns, sequence errors,
FPGA drops, host copy drops and IQ mismatches, and at most ten UHD
timeouts in a 10-minute window.

## Known limitations

- 36 critical clock-domain-crossing rows, inherited from the base
  design, remain in the capability image's CDC report for review. No
  failure has been traced to them.
- Full-rate wideband loses samples when the host is busy. Use a quiet
  host.
- 56 MS/s SC16 is not qualified over long runs on the wideband image.
- Not yet measured: transmit, calibrated RF levels, conducted tone and
  spur tests, and external-PPS failover. These need test equipment.
- An intermittent startup fault seen with the earlier narrowband
  receivers at 16 MHz was never identified. Neither released image
  contains those receivers in use.
- Qualification on a low-power host is a later step.
