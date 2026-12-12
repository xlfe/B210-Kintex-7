#!/usr/bin/env bash
set -euo pipefail
zip=B210-Kintex-7_FPGA-image_Vivado2024.1.zip
launcher=${VIVADO_LAUNCHER:-"$PWD/scripts/vivado-sandbox"}
metadata="$PWD/scripts/write-build-metadata.py"
sha256sum -c SHA256SUMS.txt
source_commit=$(git rev-parse 'v1.0^{commit}')
mkdir -p .Xil
build=$(mktemp -d "$PWD/.Xil/rebuild-v1.0.XXXXXX")
printf 'Build directory: %s\n' "$build"
git archive "$source_commit" fpga | tar -x -C "$build"
cp scripts/rebuild-release.tcl "$build/build.tcl"
unzip -p "$zip" usrp_b210_fpga.bin > "$build/released.bin"
cd "$build"
"$launcher" -mode batch -source build.tcl
python3 "$metadata" "$source_commit"
sha256sum released.bin rebuilt.bin
cmp released.bin rebuilt.bin
printf 'Rebuilt image matches the release byte for byte.\n'
