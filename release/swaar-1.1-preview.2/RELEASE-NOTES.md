# SWAAR 1.1 preview 2

This host update fixes C0-only receive on Mixed N=8. The patched UHD
runtime enables the AD9361 receive chain feeding radio 0 when a C0
lease opens. Ordinary USB I/Q can stay off. Closing the lease restores
normal UHD chain selection. The offline lane decoder emits signed
samples in I, Q order.

Reuse the FPGA assets already published in
[SWAAR 1.1 preview 1](https://github.com/xlfe/B210-Kintex-7/releases/tag/swaar-1.1-preview.1).

| Preview 1 asset | Use |
| --- | --- |
| `b210-kintex7-swaar-wideband-b61fb8fffd2402e1.bin` | Standalone SC12 wideband IQ |
| `b210-kintex7-swaar-capability-56404a1ab7690ec0.bin` | Mixed N=8 spectrum and narrowband lanes |
| `SHA256SUMS.txt` | Checksums for both raw images |

Run `sha256sum -c SHA256SUMS.txt` in the download directory. Use the
updated Nix package or build the [pinned UHD fork](https://github.com/xlfe/uhd/tree/27689daf181462bd1e04a2ccc46b6bb053da5d87)
for capability mode. The wideband image also supports stock UHD.

## Qualification

- One B210 passed three consecutive 10-minute windows in each Mixed N=8
  profile with the updated runtime. All eight lanes and both spectrum
  streams ran with ordinary RX off and with ordinary SC16 at 1 MS/s.
  The strict audits reported zero errors, including timeouts.
- Short RF tests recovered checked P25 control frames at
  50 and 250 kS/s on both the preview and SWAAR 1.0 capability builds,
  with zero ordinary RX packets. Lease close, expiry and reopen
  passed on the preview build.
- This preview is partially tested. The new host runtime was qualified
  on one unit. The 1.0 capability image received short RF checks.
  Wideband carries forward the preview 1 evidence. Sustained
  56 MS/s SC12 and wideband verification on an additional unit remain open.

[Wideband rebuild](https://github.com/xlfe/B210-Kintex-7/blob/swaar-1.1-preview.2/release/ad9361-wideband-preview/README.md) ·
[Capability rebuild](https://github.com/xlfe/B210-Kintex-7/blob/swaar-1.1-preview.2/release/mixed-n8-ad9361-preview/README.md) ·
[Preview 1 qualification](https://github.com/xlfe/B210-Kintex-7/blob/swaar-1.1-preview.1/release/swaar-1.1-preview/RELEASE-NOTES.md)
