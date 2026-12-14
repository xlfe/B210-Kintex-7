# Rebuild the standalone SC12 AD9361 preview

Build ID `b61fb8fffd2402e1`, part `xc7k325tffg676-2`.
Use Vivado 2026.2 Linux build 6713330. The source starts at
the public wideband revision `d3774b1208796c44a79e19b5beeda018ad44fe85`
and applies the two patches in this directory. The build uses a
fresh output directory and needs the wideband commit in your clone.

```fish
bash release/ad9361-wideband-preview/rebuild.sh /tmp/swaar-ad9361-preview
```

The result is `b200.bin`. The script checks the source manifest,
routed timing and the raw SHA-256. The delay screen uses the
AD9361 1.8 V CMOS limits, nominal programmed delay, a provisional
±0.25 ns board and delay-variation budget, and the 45–55% duty
cycle limit. The build retains the +189 IFCLK phase and original
GPIF route replay.

[Release notes](../swaar-1.1-preview/RELEASE-NOTES.md) · [Expected image hashes](../swaar-1.1-preview/SHA256SUMS.txt)
