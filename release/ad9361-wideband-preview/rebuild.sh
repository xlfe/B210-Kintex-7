#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-3.0-or-later
set -euo pipefail

if [[ $# != 1 ]]; then
    printf 'Usage: %s NEW_OUTPUT_DIRECTORY\n' "$0" >&2
    exit 2
fi

report=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(git -C "$report" rev-parse --show-toplevel)
source=d3774b1208796c44a79e19b5beeda018ad44fe85
launcher=${VIVADO_LAUNCHER:-vivado}
mkdir -- "$1"
work=$(realpath "$1")
build_id=b61fb8fffd2402e1

git -C "$repo" archive "$source" fpga release/lane-free-sc12 | tar -xf - -C "$work"
cp "$work"/release/lane-free-sc12/*.tcl "$work/"
(cd "$work" && sha256sum --quiet -c "$report/SOURCE.sha256")
cp "$report/audit-codec-stress.tcl" "$work/"
cd "$work"

python3 - "$report/candidate-idelay.patch" "$report/ddc-restart-clear.patch" <<'PY'
from pathlib import Path
import sys

for index, patch in enumerate(sys.argv[1:]):
    for line in Path(patch).read_text().splitlines():
        if not line.startswith("--- a/"):
            continue
        path = Path(line[6:])
        if index == 0:
            path.write_text("".join(text.rstrip() + "\n" for text in path.read_text().splitlines()))
        else:
            path.write_text(path.read_text())
PY
git apply "$report/candidate-idelay.patch"
git apply --ignore-space-change "$report/ddc-restart-clear.patch"
sed -i 's/IDELAY_VALUE(12)/IDELAY_VALUE(18)/' \
    fpga/B210_Project_Firmwire.srcs/sources_1/imports/B210_Project_Firmwire/top/b200/b200.v
"$launcher" -mode batch -source build.tcl -tclargs "$build_id" > build.log 2>&1
"$launcher" -mode batch -source apply-and-route.tcl -tclargs \
    fpga/B210_Project_Firmwire.runs/impl_1/b200_opt.dcp \
    parent-placement.tcl parent-lut-pins.tcl gpif-output-routes.tcl > route.log 2>&1
bitgen_status=0
timeout --kill-after=10s 180s "$launcher" -mode batch -source write-verified-image.tcl \
    > bitgen.log 2>&1 || bitgen_status=$?
case "$bitgen_status" in
    0) ;;
    124|137)
        if ! rg -q '^INFO: .*Bitgen Completed Successfully' bitgen.log; then
            exit "$bitgen_status"
        fi
        printf 'Bitstream generation finished before Vivado timed out. Checking the raw output.\n' >&2
        ;;
    *) exit "$bitgen_status" ;;
esac
expected=$(awk '$2 == "b210-kintex7-swaar-wideband-b61fb8fffd2402e1.bin" {print $1}' "$report/../swaar-1.1-preview/SHA256SUMS.txt")
printf '%s  b200.bin\n' "$expected" | sha256sum -c
