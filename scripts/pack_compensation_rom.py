"""Pack the symmetric D3 FIR coefficients for stopped-stream ROM lookup."""

import argparse
import json
from pathlib import Path


ROM_DEPTH = 512
FIELD_BITS = 18
COEFFICIENTS = 6
UNITY = 32768


def pack_bank(rows):
    words = [0] * ROM_DEPTH
    addresses = set()
    limit = 1 << (FIELD_BITS - 1)
    for row in rows:
        rate = row["rate"]
        if not 2 <= rate <= 128:
            continue
        halfbands = row["halfbands"]
        if halfbands not in (0, 1, 2):
            raise ValueError(f"unsupported halfband count {halfbands}")
        address = (halfbands << 7) | (rate & 127)
        if address in addresses:
            raise ValueError(f"duplicate coefficient row at address {address}")
        addresses.add(address)
        taps = row["signed_integer_taps"]
        if (len(taps) != 11 or taps != taps[::-1] or sum(taps) != UNITY
                or any(type(tap) is not int or not -limit <= tap < limit for tap in taps)):
            raise ValueError(f"invalid symmetric Q15 coefficients at R{rate} HB{halfbands}")
        words[address] = sum((tap & ((1 << FIELD_BITS) - 1)) << (FIELD_BITS * i)
                             for i, tap in enumerate(taps[:COEFFICIENTS]))
    if len(addresses) != 381:
        raise ValueError("expected every rate 2–128 and all three halfband settings")
    return words


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bank", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = json.loads(args.bank.read_text())["rows"]
    words = pack_bank(rows)
    with args.output.open("x") as stream:
        for word in words:
            stream.write(f"{word:027x}\n")


if __name__ == "__main__":
    main()
