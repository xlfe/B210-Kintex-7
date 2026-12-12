"""Generate the C2c oscillator and folded FIR memories."""

import argparse
import math
from pathlib import Path

from narrowband_reference import DECIMATIONS, MIXER_SCALE, coefficients


def write_sine(path):
    with path.open("x") as output:
        for index in range(1024):
            word = round(MIXER_SCALE * math.sin(index * math.pi / 2048))
            output.write(f"{word:05x}\n")


def write_fir(path):
    word_mask = (1 << 23) - 1
    with path.open("x") as output:
        for decimation in DECIMATIONS:
            taps = coefficients(decimation)
            centre = int(taps[8 * decimation]) & word_mask
            for phase in range(decimation):
                lanes = (int(taps[lane * decimation + phase]) & word_mask for lane in range(8))
                packed = sum(word << (23 * lane) for lane, word in enumerate(lanes))
                if phase == 0:
                    packed |= centre << (23 * 8)
                output.write(f"{packed:052x}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fir", action="store_true", help="generate the folded FIR memory")
    args = parser.parse_args()
    (write_fir if args.fir else write_sine)(args.output)


if __name__ == "__main__":
    main()
