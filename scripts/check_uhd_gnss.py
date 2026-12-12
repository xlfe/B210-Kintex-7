"""Replay captured FPGA GNSS lines through the released UHD GPS parser sources."""

import argparse
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = ("v4.9.0.0", "v4.11.0.0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="gnss.uart emitted by the portable test")
    parser.add_argument("output", type=Path, help="new build and result directory")
    parser.add_argument("--uhd-source", type=Path, required=True, help="UHD repository with release tags")
    parser.add_argument("--uhd-include", type=Path, required=True, help="installed UHD 4.9 headers")
    parser.add_argument("--boost-include", type=Path, required=True, help="Boost headers")
    args = parser.parse_args()

    config = subprocess.check_output(["uhd_config_info", "--print-all"], text=True)
    libraries = next(line.removeprefix("Library path: ") for line in config.splitlines()
                     if line.startswith("Library path: "))
    args.output.mkdir()
    for tag in VERSIONS:
        output = args.output / tag
        header = "uhdlib/usrp/gps_ctrl.hpp"
        include = output / "include"
        (include / header).parent.mkdir(parents=True)
        source = output / "gps_ctrl.cpp"
        for destination, upstream in (
            (source, "host/lib/usrp/gps_ctrl.cpp"),
            (include / header, f"host/lib/include/{header}"),
        ):
            destination.write_bytes(subprocess.check_output(
                ["git", "-C", args.uhd_source, "show", f"{tag}:{upstream}"]
            ))
        binary = output / "probe"
        subprocess.run([
            "g++", "-std=c++17", "-pthread", "-I", args.uhd_include,
            "-I", args.boost_include, "-I", include,
            ROOT / "tests/cpp/b210_gnss_probe.cpp", source,
            "-L", libraries, f"-Wl,-rpath,{libraries}", "-luhd", "-o", binary,
        ], check=True)
        with args.fixture.open("rb") as fixture:
            result = subprocess.run([binary], stdin=fixture, capture_output=True, check=True)
        (output / "probe.log").write_bytes(result.stdout + result.stderr)
        print(f"{tag}: {result.stdout.decode().strip()}")


if __name__ == "__main__":
    main()
