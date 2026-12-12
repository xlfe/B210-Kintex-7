# Rebuild the lane-free wideband image

This reproduces the released wideband image byte for byte. It needs
Vivado 2026.2 (Linux build 6713330) with a licence that covers the
`xc7k325tffg676-2` part.

The build writes generated IP, run directories and checkpoints into
the project, so use a copy of the source.

```sh
work=$(mktemp -d)
cp -a fpga release/lane-free-sc12/*.tcl "$work"/
cd "$work"
vivado -mode batch -source build.tcl -tclargs 5c12000000000021
vivado -mode batch -source apply-and-route.tcl \
    -tclargs fpga/B210_Project_Firmwire.runs/impl_1/b200_opt.dcp \
    parent-placement.tcl parent-lut-pins.tcl gpif-output-routes.tcl
vivado -mode batch -source write-verified-image.tcl
sha256sum b200.bin
```

The expected raw SHA-256 is
`8874471658b62e4af6e681b50f4c85bfcde94d1bb27b163c19ba3d0882966ce6`.

`apply-and-route.tcl` reapplies the qualified placement, LUT pin
assignments and GPIF output routes, so the FPGA-to-USB-controller
timing matches the tested image exactly.

Copy `b200.bin` to UHD's images folder as `usrp_b210_fpga.bin` to use
it.
