#!/usr/bin/env python3
"""Converts xa label lists (xa -l) to a Mesen label file (.mlb).

usage: lab2mlb.py [--header HEADER] -o OUT.mlb BANK:FILE.lab [BANK:FILE.lab ...]

xa does not know about banks, so BANK gives the 8K PRG ROM bank that the file
was assembled for. 0-2 means the three banks from $8000 to $dfff. Labels in the
RAM window at $6000 are placed in RAM bank 0. Mesen has another name for the RAM if
HEADER, the start of the ROM file, says that it has a battery.
"""

import argparse
import re
import sys

LINE = re.compile(r"^(\S+), 0x([0-9a-f]+), (\d+), 0x([0-9a-f]+)$")
SEG_ABS = 0     # constants, see SEG_* in xah.h of xa


def convert(addr, bank, ram):
    if addr < 0x0800:
        return "NesInternalRam", addr
    if 0x6000 <= addr < 0x8000:
        return ram, addr - 0x6000
    if addr >= 0x8000:
        if bank == "0-2":
            return "NesPrgRom", addr - 0x8000
        return "NesPrgRom", int(bank) * 0x2000 + (addr & 0x1FFF)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-o", dest="out", required=True)
    parser.add_argument("files", nargs="+", metavar="BANK:FILE")
    parser.add_argument("--header")
    args = parser.parse_args()

    ram = "NesWorkRam"
    if args.header:
        with open(args.header, "rb") as f:
            if f.read(16)[6] & 2:
                ram = "NesSaveRam"

    labels = {}     # name -> set of (memory type, address)
    entries = []
    for spec in args.files:
        bank, _, path = spec.partition(":")
        with open(path) as f:
            for line in f:
                match = LINE.match(line.rstrip("\n"))
                if not match:
                    sys.exit(f"{path}: unexpected line: {line.rstrip()}")
                name = match[1]
                addr, block, segment = int(match[2], 16), match[3], int(match[4], 16) & 0x0F
                if segment == SEG_ABS:
                    continue
                target = convert(addr, bank, ram)
                if target and (name, block, target) not in entries:
                    entries.append((name, block, target))
                    labels.setdefault(name, set()).add(target)

    # Labels local to a .( .) block can be reused, but Mesen needs unique names.
    lines, seen = set(), set()
    for name, block, (memory, addr) in entries:
        if len(labels[name]) > 1:
            name = f"{name}_{memory[3:6]}{addr:04X}"
        if (memory, addr) in seen:
            continue    # Mesen keeps one label per address
        seen.add((memory, addr))
        lines.add(f"{memory}:{addr:04X}:{name}")

    with open(args.out, "w", newline="\n") as f:
        f.writelines(line + "\n" for line in sorted(lines))


if __name__ == "__main__":
    main()
