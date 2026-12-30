#!/usr/bin/env python3
"""Adds the inverted characters $80-$ff to the font.

usage: mkchr.py FONT.bin OUT.chr
"""

import sys

TILE = 16       # bytes per tile, two bit planes of 8 bytes

with open(sys.argv[1], "rb") as f:
    chr_rom = bytearray(f.read())
for pos in range(128 * TILE):
    if pos % TILE < 8:
        chr_rom[128 * TILE + pos] = chr_rom[pos] ^ 0xFF
with open(sys.argv[2], "wb") as f:
    f.write(chr_rom)
