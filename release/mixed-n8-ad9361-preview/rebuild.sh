#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 ]]; then
    printf 'Usage: %s NEW_BUILD_DIRECTORY\n' "$0" >&2
    exit 2
fi
release=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(cd "$release/../.." && pwd)
mkdir -- "$1"
work=$(realpath "$1")
git -C "$repo" archive 5d339369589a0d8177647bff80d9ebbda0709465 fpga release/mixed-n8 | tar -x -C "$work"
mv "$work"/release/mixed-n8/*.tcl "$work"/
cp "$release/audit-codec-stress.tcl" "$work/"
cd "$work"
sha256sum --check --quiet "$release/SOURCE.sha256"
python3 - <<'PY'
from pathlib import Path

sources = Path('fpga/B210_Project_Firmwire.srcs/sources_1/imports/B210_Project_Firmwire')
files = [sources / 'top/b200/b200.v', sources / 'top/b200/b200_io.v',
         sources / 'lib/dsp/ddc_chain.v', Path('fpga/top/b200/b210.xdc')]
for path in files:
    path.write_text(''.join(f'{line.rstrip()}\n' for line in path.read_text().splitlines()))
PY
export GIT_CEILING_DIRECTORIES
GIT_CEILING_DIRECTORIES=$(dirname "$work")
git apply --check "$release/restart.patch"
git apply "$release/restart.patch"
build_id=56404a1ab7690ec0
vivado -mode batch -source build.tcl -tclargs "$build_id"
vivado -mode batch -source target-fast-margin.tcl \
    -tclargs fpga/B210_Project_Firmwire.runs/impl_1/b200_routed.dcp
vivado -mode batch -source write-margin-image.tcl -tclargs target-routed.dcp
printf '%s  %s\n' \
    913505eb9f705135d8f5f3f6dd03ba22d23cbd118b3f1141c9d98fbfea568f40 b200.bin |
    sha256sum --check
