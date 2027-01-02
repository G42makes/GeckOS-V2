#!/usr/bin/env python3
"""Packs files into a raw ROM image for arch/nes/fsrom.a65.

usage: mkfsrom.py -o OUT.bin --bank FIRST --banks COUNT FILE [FILE ...]

The image is mapped at $a000-$bfff, one 8K bank at a time, starting at FIRST.
Each entry is:
    .byt next_bank      ; 0 for the last entry
    .word next_addr     ; $a000..$bfff
    .word length        ; file size in bytes (0..65535)
    .asc "name",0       ; lowercase basename
    .byt ...            ; file contents (may span banks)

An entry header and name never cross a bank boundary.
"""

import argparse
import os
import struct
import sys

BANK_SIZE = 8192
WIN_BASE = 0xA000
MAXNAME = 15        # DIRBUFLEN and PATLEN in fsrom.a65


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-o", dest="out", required=True)
    parser.add_argument("--bank", type=int, required=True)
    parser.add_argument("--banks", type=int, required=True)
    parser.add_argument("files", nargs="+", metavar="FILE")
    args = parser.parse_args()

    capacity = args.banks * BANK_SIZE
    entries = []
    for path in args.files:
        name = os.path.basename(path).lower().encode("ascii") + b"\x00"
        with open(path, "rb") as f:
            data = f.read()
        if len(name) > MAXNAME + 1:
            sys.exit(f"{path}: the name is longer than {MAXNAME} characters")
        if len(data) > 0xFFFF:
            sys.exit(f"{path}: larger than 65535 bytes")
        entries.append((name, data))

    # First pass: place each entry so its header + name fit in one bank.
    offsets = []
    pos = 0
    for name, data in entries:
        hdr_len = 5 + len(name)
        if (pos % BANK_SIZE) + hdr_len > BANK_SIZE:
            pos = ((pos // BANK_SIZE) + 1) * BANK_SIZE
        offsets.append(pos)
        pos += hdr_len + len(data)

    if pos > capacity:
        sys.exit(f"fsrom: {pos} bytes needed, only {capacity} available ({args.banks} banks). "
                 "Use a larger GECKOS_PRGROM, or leave something out using WITHOUT")

    # Second pass: emit entries with next_bank / next_addr links.
    out = bytearray(b"\xff" * capacity)
    for i, (name, data) in enumerate(entries):
        start = offsets[i]
        if i + 1 < len(entries):
            nxt = offsets[i + 1]
            next_bank = args.bank + (nxt // BANK_SIZE)
            next_addr = WIN_BASE + (nxt % BANK_SIZE)
        else:
            next_bank = 0
            next_addr = 0
        blob = struct.pack("<BHH", next_bank, next_addr, len(data)) + name + data
        out[start:start + len(blob)] = blob

    with open(args.out, "wb") as f:
        f.write(out)


if __name__ == "__main__":
    main()
