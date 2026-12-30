#!/usr/bin/env python3
"""Runs test ROMs in the emulator and reports whether they pass.

usage: run_tests.py ROM.nes [ROM.nes ...]

The exit code is 0 if every ROM gave the expected result. The status block that
is read here is described in tests/testlib.i65.
"""

import argparse
import os
import sys

from mesen import Mesen, MesenError, winpath

T_PASS = 0x80
T_FAIL = 0x81

# ROMs that have to fail, with the code they have to report
EXPECT_FAIL = {"fail": 0x42}

MAX_FRAMES = 1800   # 30 seconds of NES time


class TestFailure(Exception):
    pass


def ram_size(rom):
    """PRG RAM size that the NES 2.0 header asks for."""
    with open(rom, "rb") as f:
        return 64 << (f.read(16)[10] & 0x0F)


def read_label(emu, name, length=1):
    label = emu.call("get_label_address", label=name)
    data = emu.call("read_memory", address=label["address"], length=length,
                    type=label["memoryType"], format="bytes")
    return data["bytes"]


def screenshot(emu, rom):
    path = os.path.splitext(rom)[0] + ".png"
    emu.call("advance_frame", frames=2)     # let the result appear
    # create the file first, wslpath only converts existing paths reliably
    open(path, "wb").close()
    emu.call("take_screenshot", path=winpath(path), returnImage=False, scale=2)
    return os.path.relpath(path)


def run(emu, rom):
    """Runs one ROM, returns a description of the result."""
    name = os.path.splitext(os.path.basename(rom))[0]
    emu.call("load_rom", path=winpath(rom), paused=True)
    emu.call("load_labels", path=winpath(os.path.splitext(rom)[0] + ".mlb"), replace=True)

    # The emulator has to provide exactly the RAM that was configured, or the
    # result of the RAM test would not mean anything.
    sizes = {t["name"]: t["sizeBytes"] for t in emu.call("list_memory_types")["memoryTypes"]}
    if sizes.get("nesWorkRam", 0) != ram_size(rom):
        raise TestFailure(f"emulator has {sizes.get('nesWorkRam', 0)} bytes of PRG RAM, "
                          f"the header asks for {ram_size(rom)}")

    state = emu.call("get_label_address", label="t_state")
    outcome = emu.call("run_until", maxFrames=MAX_FRAMES, timeoutMs=60000, timeout=90, condition={
        "type": "memoryEquals", "memType": state["memoryType"], "address": state["address"],
        "value": 0x80, "mask": 0x80})
    magic = bytes(read_label(emu, "t_magic", 2))
    if not outcome.get("met") or magic != b"GT":
        pc = emu.call("resolve_address", cpu=outcome["cpu"]["PC"])
        where = f"{pc['label']}+{pc['labelOffset']}" if pc.get("label") else "unknown code"
        raise TestFailure(f"no result after {outcome['framesAdvanced']} frames "
                          f"({outcome['stopReason']}), PC=${outcome['cpu']['PC']:04X} in {where}, "
                          f"screen: {screenshot(emu, rom)}")

    result = read_label(emu, "t_state")[0]
    if result == T_FAIL:
        code, a, x, y = (read_label(emu, n)[0] for n in ("t_code", "t_a", "t_x", "t_y"))
        if EXPECT_FAIL.get(name) == code:
            return f"failed with code ${code:02X}, as it has to"
        raise TestFailure(f"code ${code:02X}, A=${a:02X} X=${x:02X} Y=${y:02X}, "
                          f"screen: {screenshot(emu, rom)}")
    if result != T_PASS:
        raise TestFailure(f"unknown state ${result:02X}")
    if name in EXPECT_FAIL:
        raise TestFailure("passed, but has to fail")
    return f"{outcome['framesAdvanced']} frames"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("roms", nargs="+", metavar="ROM")
    args = parser.parse_args()

    failed = 0
    try:
        with Mesen(os.path.join(os.path.dirname(os.path.abspath(args.roms[0])), "results")) as emu:
            for rom in args.roms:
                try:
                    print(f"ok    {rom}: {run(emu, rom)}", flush=True)
                except TestFailure as e:
                    failed += 1
                    print(f"FAIL  {rom}: {e}", flush=True)
    except MesenError as e:
        sys.exit(f"run_tests: {e}")
    print(f"{len(args.roms) - failed} of {len(args.roms)} tests ok")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
