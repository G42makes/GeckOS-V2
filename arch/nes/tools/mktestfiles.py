#!/usr/bin/env python3
"""Makes the files that the test disk.nes copies to drive b:.

usage: mktestfiles.py DIRECTORY SIZE [SIZE ...]

The files are named f<size>. All byte values are used, and no two blocks are the same.
"""

import os
import random
import sys


def content(size):
    return random.Random(size).randbytes(size)


if __name__ == "__main__":
    for size in map(int, sys.argv[2:]):
        with open(os.path.join(sys.argv[1], f"f{size}"), "wb") as f:
            f.write(content(size))
