# Rebuild the Mixed N=8 AD9361 preview

Build ID `56404a1ab7690ec0`, part `xc7k325tffg676-2`.
Use Vivado 2026.2 Linux build 6713330. The recipe starts from the
public Mixed N=8 source at `5d339369589a0d8177647bff80d9ebbda0709465`.
It verifies the exported inputs, applies the AD9361 and DDC changes,
and builds in a new directory. The generated IP retains the 40 MHz
spectrum reference and original GPIF clocks. It adds a 200 MHz output
for the AD9361 input-delay controller.

```fish
bash release/mixed-n8-ad9361-preview/rebuild.sh /tmp/swaar-mixed-preview
```

The result is `b200.bin`. Check that its raw SHA-256 is
`913505eb9f705135d8f5f3f6dd03ba22d23cbd118b3f1141c9d98fbfea568f40`.
The codec stress check uses the modelled 1.8 V CMOS port delays,
±0.25 ns board and delay variation, and the 45–55% duty-cycle limit.
