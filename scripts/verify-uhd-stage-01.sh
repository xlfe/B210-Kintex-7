#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 ]]; then
    printf 'Usage: %s UHD_BUILD_OUTPUT_DIRECTORY\n' "$0" >&2
    exit 2
fi
out=$(cd -- "$1" && pwd)
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
expected=0d7ed3b1a4e301032b0c6b04799d7631c5098528
if [[ $(<"$out/uhd-source-commit.txt") != "$expected" ]]; then
    printf 'Unexpected UHD source commit\n' >&2
    exit 1
fi
patch=
if [[ -f "$out/uhd-patch-sha256.txt" ]]; then
    patch=applied
fi
python=$(command -v python3)
benchmark="$out/install/lib/uhd/examples/benchmark_rate"
ldd "$benchmark" > "$out/benchmark-linkage.txt"
library=$(awk '$1 ~ /^libuhd\.so/ && $2 == "=>" {print $3}' "$out/benchmark-linkage.txt")
if [[ -z $library || ! -f $library || $(realpath -- "$library") != "$out/install/lib/"* ]]; then
    printf 'benchmark_rate must load libuhd from this build\n' >&2
    exit 1
fi
sha256sum "$benchmark" "$library" > "$out/runtime-sha256.txt"

"$out/install/bin/uhd_config_info" --version | tee "$out/version.txt"
version=$(<"$out/version.txt")
if [[ $version != "UHD 4.11.0."*"-g${expected:0:8}" ]]; then
    printf 'Unexpected installed UHD version: %s\n' "$version" >&2
    exit 1
fi
benchmark_status=0
"$benchmark" --help > "$out/benchmark-help.txt" 2>&1 ||
    benchmark_status=$?
if [[ $benchmark_status != 0 && $benchmark_status != 255 ]]; then
    printf 'Unexpected benchmark_rate --help status: %s\n' "$benchmark_status" >&2
    exit 1
fi
grep -q -- '--rx_rate' "$out/benchmark-help.txt"
PYTHONPATH="$out/install/lib/uhd-python" "$python" - "$out/install" "$patch" "${version#UHD }" <<'PYTHON'
from pathlib import Path
import sys
import uhd

prefix = Path(sys.argv[1]).resolve()
assert Path(uhd.__file__).resolve().is_relative_to(prefix)
assert uhd.__version__ == sys.argv[3], uhd.__version__
assert hasattr(uhd.usrp.RXStreamer, "get_stream_info")
if sys.argv[2]:
    from uhd.libpyuhd import property_tree

    for name in ("access_uint32", "access_uint64", "access_byte_vector"):
        assert hasattr(property_tree, name), name
PYTHON

PYTHONPATH="$out/install/lib/uhd-python" "$python" "$repo/scripts/capture_iq.py" --help \
    > "$out/capture-help.txt"
printf 'UHD qualification logs: %s\n' "$out"
