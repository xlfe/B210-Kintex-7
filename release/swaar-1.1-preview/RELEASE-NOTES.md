# SWAAR 1.1 preview 1

This partially tested preview updates both SWAAR FPGA images. The AD9361 interface
uses the corrected frame order and frame-phased clock from
[David A. Roberts's fork](https://github.com/davidar/B210-Kintex-7/commit/de161e9f5d17f5f9c5dfa4d8fc9b0a44b0cf9833).
The FPGA adds calibrated input delay and clears the half-band filters
between receive bursts so both channels start with the same filter state.

| File | Image |
| --- | --- |
| `b210-kintex7-swaar-wideband-b61fb8fffd2402e1.bin` | Standalone SC12 wideband IQ |
| `b210-kintex7-swaar-capability-56404a1ab7690ec0.bin` | Mixed N=8 spectrum and mixed-rate narrowband lanes |
| `SHA256SUMS.txt` | SHA-256 checksums for both raw images |

Run `sha256sum -c SHA256SUMS.txt` with both downloaded images in the
same directory. The Nix package selects these images with `b210-swaar
wideband` and `b210-swaar capability`. For an existing UHD installation,
pass `fpga=<absolute path to the .bin>` in the device arguments. The
pinned UHD 4.11 fork supports FPGA DNA selection when two boards report
the same USB serial.

## Standalone SC12

Board 2 passed both receive-only jack checks at 500 kS/s in single-
and dual-channel receive. The physical RX1 jack maps to subdevice
`A:A` and physical RX2 maps to `A:B`. Set UHD antenna `RX2` for either
receive-only jack. Board 2 passed 48 dual-RX starts at 4 and 7.68 MS/s
per channel, including UHD's combined streamer, with matching timestamps
and zero-sample lag. A separate build reproduced the bitstream.
Sustained 56 MS/s SC12 and second-board verification remain open.
TX ordering was checked in simulation.

## Mixed N=8

The candidate preserves the 224 MHz spectrum clock and the forwarded
GPIF phase. Its routed timing and AD9361 stress checks passed. Board 2
passed direct 56 MHz startup and short receive captures with all eight
narrowband lane slots and both spectrum streams. The two profiles use
ordinary RX off and ordinary SC16 RX at 1 MS/s. The RX-off run
recorded five 10-minute windows with zero FPGA or host copy drops. It
was stopped before the final lane and spectrum audit, and the sustained
1 MS/s run was skipped. The sustained release gate remains incomplete.

[Wideband rebuild](../ad9361-wideband-preview/README.md) · [Capability rebuild](../mixed-n8-ad9361-preview/README.md)
