#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 && $# != 3 ]]; then
    printf 'Usage: %s UHD_4_11_SOURCE NEW_OUTPUT_DIRECTORY [C0_PATCH]\n' "$0" >&2
    exit 2
fi
for program in cmake ctest git make gcc g++ ldd realpath awk pkg-config python3 sha256sum; do
    if ! command -v "$program" >/dev/null; then
        printf 'Required tool missing from the project shell: %s\n' "$program" >&2
        exit 1
    fi
done

source_dir=$(cd -- "$1" && pwd)
expected=0d7ed3b1a4e301032b0c6b04799d7631c5098528
if [[ $(git -C "$source_dir" rev-parse HEAD) != "$expected" ||
      -n $(git -C "$source_dir" status --porcelain --untracked-files=normal) ]]; then
    printf 'Use an unmodified checkout of UHD v4.11.0.0 (%s).\n' "$expected" >&2
    exit 1
fi

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
patch=
demux_test=
if [[ $# == 3 ]]; then
    patch=$(realpath -- "$3")
    git -C "$source_dir" apply --check "$patch"
fi
python=$(command -v python3)
"$python" -c 'import mako, numpy, requests, ruamel.yaml, setuptools'
pkg-config --exists libusb-1.0 || {
    printf 'Required libusb-1.0 package missing from the project shell\n' >&2
    exit 1
}
mkdir -- "$2"
out=$(cd -- "$2" && pwd)
printf '%s\n' "$expected" > "$out/uhd-source-commit.txt"
if [[ -n $patch ]]; then
    git clone --quiet --local --no-checkout -- "$source_dir" "$out/source"
    source_dir="$out/source"
    git -C "$source_dir" checkout --quiet --detach "$expected"
    git -C "$source_dir" apply "$patch"
    sha256sum "$patch" > "$out/uhd-patch-sha256.txt"
    demux_test="$repo/tests/uhd_c0_demux.cpp"
fi

# The clone is a B2xx USB device. Embedded MPM devices are outside this build.
cmake -S "$source_dir/host" -B "$out/build" -G 'Unix Makefiles' \
    -DCMAKE_PROJECT_INCLUDE="$repo/scripts/uhd-b200-python.cmake" \
    -DB210_C0_DEMUX_TEST="$demux_test" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$out/install" \
    -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_INSTALL_RPATH="$out/install/lib" \
    -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=ON -DPYTHON_EXECUTABLE="$python" \
    -DUHD_PYTHON_DIR=lib/uhd-python -DENABLE_MPMD=OFF -DENABLE_B200=ON \
    -DENABLE_EXAMPLES=ON -DENABLE_UTILS=ON -DENABLE_TESTS=ON -DENABLE_PYTHON_API=ON \
    2>&1 | tee "$out/configure.log"
cmake --build "$out/build" --parallel "${UHD_BUILD_JOBS:-2}" 2>&1 | tee "$out/build.log"
ctest --test-dir "$out/build" --no-tests=error --output-on-failure 2>&1 | tee "$out/ctest.log"
cmake --install "$out/build" 2>&1 | tee "$out/install.log"

"$repo/scripts/verify-uhd-stage-01.sh" "$out"
