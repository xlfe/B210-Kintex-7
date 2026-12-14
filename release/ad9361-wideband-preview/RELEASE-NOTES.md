# SWAAR 1.1 standalone SC12 preview 1

This Linux receive-only preview updates the standalone SC12 FPGA
image. It makes both receive-only jacks keep their UHD subdevice
when switching between single- and dual-channel receive.

| Physical jack | UHD subdevice | UHD antenna |
| --- | --- | --- |
| RX1 | `A:A` | `RX2` |
| RX2 | `A:B` | `RX2` |

The FPGA adopts the AD9361 frame ordering and clock changes from
[David A. Roberts's fork](https://github.com/davidar/B210-Kintex-7/commit/de161e9f5d17f5f9c5dfa4d8fc9b0a44b0cf9833).
It adds calibrated input delay and clears the half-band filters
after a receive burst so both channels start with the same
filter state.

## Downloads

| File | Purpose |
| --- | --- |
| `b210-kintex7-swaar-wideband-b61fb8fffd2402e1.bin` | Standalone SC12 preview, build `b61fb8fffd2402e1` |
| `b210-kintex7-swaar-wideband-5c12000000000021.bin` | SWAAR 1.0 standalone SC12 rollback |
| `SHA256SUMS.txt` | SHA-256 checksums for both raw images |

Verify the downloads with `sha256sum -c SHA256SUMS.txt`. Select the
preview explicitly with UHD's `fpga=<absolute path to the .bin>`
device argument. To roll back, select the other image the same
way. The [pinned UHD fork](../../uhd) supports selection by FPGA DNA
when two boards report the same USB serial. Qualification used the
patched UHD 4.11 host runtime.

## Qualification scope

One Kintex-7 board on USB 3 passed both physical jack checks at
500 kS/s in single- and dual-channel receive. The
preview passed 48 dual-RX starts at 4 and 7.68 MS/s per channel,
including UHD's combined streamer, with matching timestamps and
zero-sample lag. Vivado 2026.2 passed routed timing and the
AD9361 duty-cycle checks using the documented board-delay budget.
An independent build matched the test image byte for byte.

The preview remains separate from the SWAAR 1.0 default. Its
remaining release checks are the second-board comparison and
the sustained 56 MS/s SC12 receive runs. TX ordering was checked
in simulation. The Mixed N=8 capability image is outside this preview.
[Rebuild instructions](README.md)
