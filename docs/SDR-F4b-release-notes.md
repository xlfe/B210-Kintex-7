# F4b PPS source selection

F4b uses UHD's time source setting to choose which PPS reaches the
FPGA timekeepers and the CLK LED. Select `gpsdo` for onboard GNSS,
`external` for the MMCX input, `internal` for the FPGA generator,
or `none` to disable PPS.

If the MMCX input is disconnected, `external` produces no PPS even
while the onboard GNSS supplies pulses. Select `gpsdo` for those
pulses. Stock UHD exposes that selection after the GNSS probe
succeeds. PPS selection is independent of the UHD reference clock
source setting.

The first pulse after a source change follows the next clean rising
edge of the new source. Switching while a pulse is high can truncate
the old pulse. The FPGA waits for the new source to go low before
accepting its next rise. Automatic failover is a separate stage.

The [F4b procedure](SDR-F4b-pps-sources.md) covers PPS health
readback, board validation and F4a rollback.
