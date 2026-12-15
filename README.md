# B210-Kintex7-SWAAR

An improved version of the vendor's original release for the **OpenSourceSDRLab B210 Kintex-7**, a USRP B210-compatible software-defined radio that pairs the Analog Devices AD9361 RF transceiver with a Xilinx Kintex-7 FPGA.

This fork keeps OpenSourceSDRLab's schematic, mechanical files and FPGA source project, and adds fixes and features on top of their original release. It is not affiliated with or supported by OpenSourceSDRLab.

<p align="center">
  <img src="images/B210-Kintex-7-main.jpg" alt="B210 Kintex-7" width="45%">
  <img src="images/B210-Kintex-7-angle-1.jpg" alt="B210 Kintex-7, angled view" width="45%">
</p>

## Current release

[SWAAR 1.1 preview 2](https://github.com/xlfe/B210-Kintex-7/releases/tag/swaar-1.1-preview.2) is the current
host software release. It uses the FPGA images from preview 1. See the
[downloads](#downloads-releases) and [release notes](release/swaar-1.1-preview.2/RELEASE-NOTES.md).

## What this fork changes

The [evidence summaries](docs/evidence) describe the earlier FPGA work.
The current release notes describe the image-specific qualification.

### 1. Foundation: reproducible build, identity, test patterns and clock-crossing fixes

- **Vivado 2026.2 build.** The vendor's IP configurations are upgraded
  for Vivado 2026.2. Two fresh builds produced the same image byte for
  byte, so every later image starts from a reproducible base.
- **Control interface and build ID.** The FPGA reports a magic number,
  interface version, capability bitmap and 64-bit build ID through the
  UHD user-settings bus, so software can tell which image is loaded.
  Stock UHD keeps working.
- **Digital test patterns.** Each radio can inject a constant, impulse,
  tone or PRBS before the DDC, off by default. This checks the whole
  digital receive path without RF equipment.
- **Clock-crossing constraints.** Blanket false paths between the bus
  and radio clocks are replaced with constraints that keep FIFO
  datapath and bus-skew limits checked by the tools.

Evidence: [foundation](docs/evidence/1-foundation.md). Design notes:
[F0b](docs/SDR-F0b-development-control.md),
[F2a](docs/SDR-F2a-control-identity.md),
[F2b](docs/SDR-F2b-rx-pattern.md),
[F3a](docs/SDR-F3a-cdc-constraints.md).

### 2. DSP fixes: rounding, saturation, CIC compensation and a wideband FIR

- **RX CIC rounding.** An independent signed round-half-to-even and
  saturating reducer replaces truncation after the RX CIC, with a
  run-time switch back to the vendor behaviour.
- **TX CIC and the remaining narrowing stages.** The same treatment
  for the TX CIC, the RX CORDIC, the RX pre-scaler and the RX and TX
  output stages, so no stage wraps around on overflow. Each has a
  vendor mode.
- **CIC passband compensation.** A bypassable 11-tap compensation
  filter, off by default, selected by CIC rate and halfband setting,
  flattens the passband at odd decimation rates. DC gain is one, so
  UHD scaling is unchanged.
- **Wideband RX FIR.** A 33-tap FIR, off by default, flattens the band
  edges at 56 MS/s.

Evidence: [DSP fixes](docs/evidence/2-dsp-fixes.md). Design notes:
[D1](docs/SDR-D1-runtime-rx-cic.md),
[D2 TX CIC](docs/SDR-D2-runtime-tx-cic.md),
[D2 RX CORDIC](docs/SDR-D2-rx-cordic.md),
[D2 RX pre-scaler](docs/SDR-D2-rx-prescaler.md),
[D2 RX output](docs/SDR-D2-rx-output.md),
[D2 TX output](docs/SDR-D2-tx-output.md),
[D3](docs/SDR-D3-cic-compensation.md),
[D4](docs/SDR-D4-wideband-rx.md).

### 3. GNSS, PPS, ADC monitoring, extension transport and clock correction

- **GNSS in the FPGA.** The on-board GNSS module's UART feeds UHD's GPS
  sensors, so position, time and lock status appear in stock UHD.
- **PPS sources.** GNSS, external (MMCX), internal and none follow the
  UHD time-source setting, with source health, loss and recovery
  reported.
- **Automatic PPS selection.** An opt-in automatic mode chooses GNSS
  only while its period and age are healthy. Manual stays the default.
- **ADC overload monitoring.** Passive per-channel peak and clipping
  counters on the raw ADC samples, readable while setting gain.
- **C0 extension transport.** A separate stream (ID `0xC0`) after the
  stock RX streams carries new FPGA data products to the host without
  disturbing stock streaming. The host side is the UHD fork in this
  release.
- **GNSS clock measurement and correction.** The FPGA measures the
  board clock against GNSS PPS in parts per billion, and opt-in host
  tuning corrects RX and TX frequency from it, falling back to nominal
  when the reference is unhealthy.

Evidence: [GNSS, PPS, ADC, C0 and clock](docs/evidence/3-gnss-adc-c0-clock.md).
Design notes: [F4a](docs/SDR-F4a-gnss-uart.md),
[F4b](docs/SDR-F4b-pps-sources.md),
[F4c](docs/SDR-F4c-automatic-pps.md),
[F5](docs/SDR-F5-adc-telemetry.md),
[C0](docs/SDR-C0-extension-transport.md),
[C1a](docs/SDR-C1a-gnss-clock.md),
[C1b](docs/SDR-C1b-frequency-correction.md).

### 4. FPGA spectrum, survey sweep and the first narrowband receivers

- **FPGA spectrum (C2a).** A windowed 1,024-point FFT on each radio's
  pre-DDC samples, with averaging and peak hold, sent as timestamped
  reports over the C0 stream. The host sees the full span whatever its
  load.
- **Survey sweep (C2b).** Host tools step the tuner and stitch tagged
  spectrum frames into an occupancy map over a wide range.
- **Eight narrowband receivers (C2c).** Independent digital
  down-converters with their own frequency, decimation and timestamped
  stream.
- **GNSS sentence translation.** GN talker sentences are translated to
  GP with regenerated checksums, so UHD's GPS parser accepts them.

The original C2c receivers required a stepped UHD start from 16 MHz.
The released Mixed N=8 image starts directly at a 56 MHz master clock.

Evidence: [spectrum and narrowband](docs/evidence/4-spectrum-narrowband.md).
Design notes: [C2a](docs/SDR-C2a-fpga-spectrum.md),
[C2b](docs/SDR-C2b-survey.md),
[C2c](docs/SDR-C2c-narrowband.md),
[integration](docs/SDR-D4-C2c-integration.md).

### 5. Capability mode, GPIF timing fix, SC12 fix and direct start

- **Capability mode.** The FPGA reduces the data so the host never
  needs full-rate IQ:
  - a configurable spectrum on both radios: 512 to 4,096 points,
    averaging, mean or peak hold, dB output and a zoom mode;
  - eight narrowband lanes with mixed rates from 2 MS/s to 50 kS/s,
    retuned at run time without disturbing each other;
  - all lanes packed into one packet per 80 µs window, with buffering
    for several milliseconds of host pauses.

  A typical configuration sends about 22 MB/s in place of 224 MB/s.
- **GPIF timing fix.** The FPGA-to-USB-controller clock now sits in the
  middle of its timing window. The vendor setting sat at the edge and
  silently corrupted received data bit 6.
- **SC12 packer fix.** Positive full-scale samples in every second
  position were clipped to half scale in the 12-bit wire format.
- **Direct start at 56 MHz.** The original narrowband receivers, which
  broke a direct UHD start, are replaced.
- **FPGA DNA readback.** Each board's FPGA identity is readable.

The [capability rebuild recipe](release/mixed-n8-ad9361-preview/README.md)
starts from the Mixed N=8 source and applies the current release fixes.

Evidence: [capability mode](docs/evidence/5-capability.md). Design
note: [capability mode](docs/SDR-capability-mode.md).

### 6. Host tools for capability mode

Python libraries for the lane and spectrum packet formats and for lane
and spectrum control, with tests, and C++ tools: an offline frame
decoder, an FPGA DNA reader and the reference receiver used to qualify
this release. See [host/README.md](host/README.md).

### 7. AD9361 channel mapping and receive startup

Both images use corrected AD9361 frame order, a frame-phased clock,
and calibrated FPGA input delay. The half-band filters clear between
receive bursts so both channels start with the same filter state.

| Physical receive-only jack | UHD subdevice | UHD antenna |
| --- | --- | --- |
| RX1 | `A:A` | `RX2` |
| RX2 | `A:B` | `RX2` |

The patched [`uhd`](uhd) submodule can discover FPGA identities with
`uhd_find_devices --args type=b200,dna=any`. Use `dna=<FPGA DNA>` in the
UHD device arguments to select a board when USB serials match. The same
UHD build exposes the C0 stream used by the capability host tools
and enables the receive chain while the C0 lease is active.

This host update reuses both preview 1 bitstreams. One B210 passed
three consecutive ten-minute Mixed N=8 windows in each ordinary RX
profile. Wideband retains its preview 1 jack and receive restart checks.
See the [release notes](release/swaar-1.1-preview.2/RELEASE-NOTES.md)
for test scope and remaining board coverage.

### 8. Nix deployment

The flake packages the preview 2 host software. Both image defaults
fetch the verified preview 1 assets.

The flake installs everything on one Nix or NixOS host:

- both release images, downloaded from the release and checked by
  SHA-256;
- UHD 4.11.0.0 built from the patched [`uhd`](uhd) fork;
- the host tools, and SoapySDR with SoapyUHD built against the
  patched UHD;
- `b210-swaar`, which picks the FPGA image per command.

Choose the image when you run a program. UHD loads it when it opens
the board:

```sh
b210-swaar wideband uhd_usrp_probe
b210-swaar capability b210-capability-rx ...
uhd_usrp_probe --args "fpga=$(b210-swaar path capability)"
```

On NixOS, add the module:

```nix
{
  inputs.b210-swaar.url = "github:xlfe/B210-Kintex-7/B210-Kintex7-SWAAR";
  # in your system configuration:
  imports = [ inputs.b210-swaar.nixosModules.default ];
  services.b210-swaar = {
    enable = true;
    defaultImage = "wideband"; # or "capability"
  };
}
```

The module sets `UHD_IMAGES_DIR` to the default image and installs
UHD's udev rules. Without NixOS, use `nix run
github:xlfe/B210-Kintex-7/B210-Kintex7-SWAAR -- wideband uhd_usrp_probe`.

## Product link

<https://opensourcesdrlab.com/products/b210-kintex-7>

## About the board

- RF transceiver: Analog Devices **AD9361**, 2 TX + 2 RX full duplex, 70 MHz to 6 GHz, up to 56 MHz real-time bandwidth
- RF ports: TRX1, RX1, RX2, TRX2 on SMA connectors; frequency-divided RF front end as on the original USRP B210
- FPGA: Xilinx **Kintex-7 XC7K325T** in place of the Spartan-6 of the original B210; released FPGA builds use **Vivado 2026.2**
- Host interface: **USB 3.0 Type-C** through a Cypress/Infineon CYUSB3014 (FX3) controller
- Timing: external **10 MHz** and **PPS** inputs (MMCX) and an **onboard GPS module** (MMCX antenna input); the GPSDO slot of the original B210 is removed
- Size: 70 × 97 × 11.5 mm
- Software: works with the Ettus Research **UHD** driver and UHD-based applications (GNU Radio, SDRangel, Gqrx and others). The board needs its own FPGA image, `usrp_b210_fpga.bin`, from this repository's Releases; the stock Ettus image does not run on it.

## Quick start

1. Install UHD from Ettus Research (Windows installer, or the `uhd-host` package on Ubuntu) and download its standard images.
2. Choose the current [wideband or capability image](#downloads-releases). Install it as `usrp_b210_fpga.bin` in the UHD images folder, or pass its absolute path with the UHD device argument `fpga=`.
3. Connect the board to a USB 3.0 port and run `uhd_find_devices` and `uhd_usrp_probe`.
4. For capability mode, build the patched UHD from the `uhd` submodule (`git submodule update --init`) and the [host tools](host/README.md).

The full steps are in the **[Quick Start Guide](docs/Quick-Start-Guide.md)** ([PDF](docs/Quick-Start-Guide.pdf)).

## User manual

The detailed user manual (Windows and Ubuntu setup, SDRangel, URH, GNU Radio, SDR# and Gqrx) is on our blog: <https://blog.opensourcesdrlab.com/archives/kintex-7-usrp-b210-user-manual>

## Repository layout

| Path | Contents |
|---|---|
| `hardware/B210-Kintex-7_Schematic.pdf` | Board schematic, revision V2.1 (PDF) |
| `hardware/mechanical/` | Board outline (DWG) and 3D model (STEP) |
| `fpga/` | Vivado project of the FPGA image (`B210_Project_Firmwire.xpr`), based on the Ettus Research USRP B200/B210 FPGA design. Upgraded for Vivado 2026.2 in this fork |
| `examples/gnuradio/` | GNU Radio Companion example flowgraphs |
| `docs/` | Quick Start Guide (Markdown and PDF), FPGA design notes (`SDR-*.md`) and [evidence summaries](docs/evidence) |
| `tests/` | Offline test suite: RTL testbenches, cocotb and Python model tests |
| `scripts/` | Build, rebuild, timing and CDC report, and analysis scripts |
| `host/` | Host tools for capability mode: Python libraries and C++ programs |
| `release/` | Exact build steps and expected hashes for the released images |
| `uhd/` | Submodule: UHD 4.11.0.0 with the C0 extension patches, needed for capability mode |
| `flake.nix`, `nix/` | Nix packages and a NixOS module for the images, patched UHD and tools |
| `images/` | Product photos |

## Downloads (Releases)

Both images are attached to [SWAAR 1.1 preview 1](https://github.com/xlfe/B210-Kintex-7/releases/tag/swaar-1.1-preview.1).

| File | Use |
| --- | --- |
| [Wideband `.bin`](https://github.com/xlfe/B210-Kintex-7/releases/download/swaar-1.1-preview.1/b210-kintex7-swaar-wideband-b61fb8fffd2402e1.bin) | Standalone full-rate SC12 IQ with stock or patched UHD. [Rebuild](release/ad9361-wideband-preview/README.md) |
| [Capability `.bin`](https://github.com/xlfe/B210-Kintex-7/releases/download/swaar-1.1-preview.1/b210-kintex7-swaar-capability-56404a1ab7690ec0.bin) | Mixed N=8 spectrum and eight narrowband lanes with patched UHD. [Rebuild](release/mixed-n8-ad9361-preview/README.md) |
| [SHA256SUMS.txt](https://github.com/xlfe/B210-Kintex-7/releases/download/swaar-1.1-preview.1/SHA256SUMS.txt) | Checksums for both images. [Repository copy](release/swaar-1.1-preview/SHA256SUMS.txt) |

Earlier releases include [SWAAR 1.1 preview 1](https://github.com/xlfe/B210-Kintex-7/releases/tag/swaar-1.1-preview.1) and [SWAAR 1.0](https://github.com/xlfe/B210-Kintex-7/releases/tag/swaar-1.0). See the [release archive](https://github.com/xlfe/B210-Kintex-7/releases).

The vendor's original image (`B210-Kintex-7_FPGA-image_Vivado2024.1.zip`, FPGA image V2.0) is on OpenSourceSDRLab's own repository.

Check a download with `shasum -a 256 -c SHA256SUMS.txt` (macOS / Linux) or `certutil -hashfile <file> SHA256` (Windows).

## Licence

Files created by OpenSourceSDRLab are released under the [Apache License 2.0](LICENSE). The FPGA design in `fpga/` is derived from the Ettus Research USRP FPGA code in UHD and remains under the GNU LGPL v3 ([fpga/LICENSE.md](fpga/LICENSE.md)); Xilinx IP configuration files remain under Xilinx/AMD terms. See [NOTICE.md](NOTICE.md) for the file-by-file list.

---
<sub>© 2026 OpenSourceSDRLab. All rights reserved. · <a href="https://www.opensourcesdrlab.com">www.opensourcesdrlab.com</a></sub>
