# Rebuild the Mixed N=8 capability image

This reproduces the released capability image byte for byte. It needs
Vivado 2026.2 (Linux build 6713330) with a licence that covers the
`xc7k325tffg676-2` part.

The build writes generated IP, run directories and checkpoints into
the project, so use a copy of the source.

```sh
work=$(mktemp -d)
cp -a fpga release/mixed-n8/*.tcl "$work"/
cd "$work"
vivado -mode batch -source build.tcl -tclargs ca08000000000006
vivado -mode batch -source target-fast-margin.tcl \
    -tclargs fpga/B210_Project_Firmwire.runs/impl_1/b200_routed.dcp
vivado -mode batch -source write-margin-image.tcl -tclargs target-routed.dcp
sha256sum b200.bin
```

The expected raw SHA-256 is
`548f4309319a1a178ee1e6324ddbf4c02b0b4ac745249ecdb8cfa099d1ad566f`.

What each step does:

1. `build.tcl` sets the build ID, sets the forwarded GPIF clock
   (IFCLK) phase to −121.5° (the "+189 steps" setting), regenerates the
   IP and runs synthesis, placement and routing.
2. `target-fast-margin.tcl` reruns physical optimisation with 0.100 ns
   of temporary setup uncertainty on the 224 MHz processing clock, then
   restores the uncertainty to zero for sign-off. This lifts the setup
   slack from +0.004 ns to +0.101 ns without changing the GPIF pins.
3. `write-margin-image.tcl` refuses to write an image with any failing
   setup or hold path, then writes `b200.bin`.

Copy `b200.bin` to UHD's images folder as `usrp_b210_fpga.bin` to use
it.
