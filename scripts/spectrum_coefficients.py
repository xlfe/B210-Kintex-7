"""Generate the window and twiddle tables shared by the C2a FFT model."""

import argparse
from pathlib import Path

from spectrum_reference import SpectrumFFT


def write_tables(fft, output):
    with (output / "spectrum_window.mem").open("x") as stream:
        for weight in fft.window:
            stream.write(f"{weight:05x}\n")
    with (output / "spectrum_twiddle.mem").open("x") as stream:
        for i, q in fft.twiddles:
            stream.write(f"{((i & 0x3ffff) << 18) | (q & 0x3ffff):09x}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for both memory files")
    parser.add_argument("--size", type=int, default=1024)
    args = parser.parse_args()
    fft = SpectrumFFT(args.size)
    args.output.mkdir()
    write_tables(fft, args.output)


if __name__ == "__main__":
    main()
