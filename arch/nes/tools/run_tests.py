#!/usr/bin/env python3
"""Runs test ROMs in the emulator and reports whether they pass.

usage: run_tests.py ROM.nes [ROM.nes ...]

The exit code is 0 if every ROM gave the expected result. The status block that
is read here is described in tests/testlib.i65.
"""

import argparse
import glob
import os
import random
import re
import shutil
import sys

from mesen import SAVES, Mesen, MesenError, winpath
from mktestfiles import content
from ramdisk import DS_NEW, DiskError, RamDisk

T_PASS = 0x80
T_FAIL = 0x81

# ROMs that have to fail, with the code they have to report
EXPECT_FAIL = {"fail": 0x42}

MAX_FRAMES = 1800   # 30 seconds of NES time


class TestFailure(Exception):
    pass


# Family BASIC keyboard matrix as documented on nesdev.org: $4017 bits 4-1 of
# column 0, then of column 1.
KEY_MATRIX = """
    rbracket lbracket return f8       stop yen rshift kana
    semicolon colon at f7             caret minus slash underscore
    k l o f6                          0 p comma dot
    j u i f5                          8 9 n m
    h g y f4                          6 7 v b
    d r t f3                          4 5 c f
    a s w f2                          3 e z x
    ctrl q esc f1                     2 1 grph lshift
    left right up clrhome             ins del space down
"""

KEY_CODES = {
    "rbracket": "]", "lbracket": "[", "return": "\r", "yen": "\\", "semicolon": ";",
    "colon": ":", "at": "@", "caret": "^", "minus": "-", "slash": "/", "underscore": "_",
    "comma": ",", "dot": ".", "esc": "\x1b", "space": " ", "del": "\x08",
    # include/tcdefs.i65
    "left": "\x80", "right": "\x81", "up": "\x82", "down": "\x83", "clrhome": "\x84", "ins": "\x87",
    **{c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    **{f"f{n}": chr(0xF0 + n) for n in range(1, 9)},
    "stop": "\x03",
    "rshift": None, "lshift": None, "ctrl": None, "grph": None, "kana": None,
}

KEY_COMBINATIONS = [
    *((("lshift", c), c.upper()) for c in "abcdefghijklmnopqrstuvwxyz"),
    *((("rshift", key), code) for key, code in zip("123456789", "!\"#$%&'()")),
    (("lshift", "minus"), "="), (("lshift", "semicolon"), "+"), (("lshift", "colon"), "*"),
    (("lshift", "comma"), "<"), (("lshift", "dot"), ">"), (("lshift", "slash"), "?"),
    (("rshift", "at"), "`"), (("rshift", "lbracket"), "{"), (("rshift", "yen"), "|"),
    (("rshift", "rbracket"), "}"), (("rshift", "caret"), "~"),
    (("lshift", "return"), "\n"), (("lshift", "clrhome"), "\x85"), (("lshift", "del"), "\x86"),
    (("ctrl", "d"), "\x04"), (("ctrl", "z"), "\x1a"), (("ctrl", "1"), "1"),
]


class Keyboard:
    """Presses keys of the emulated keyboard, see keyboard.lua."""

    ROWS = [line.split() for line in KEY_MATRIX.strip().splitlines()]
    PLACE = {key: (row, 0x80 >> i) for row, keys in enumerate(ROWS) for i, key in enumerate(keys)}
    # how to type each character
    TYPE = {code: (key,) for key, code in KEY_CODES.items() if code}
    TYPE.update({code: keys for keys, code in KEY_COMBINATIONS if keys[0] != "ctrl"})

    def __init__(self, emu):
        self.emu = emu
        self.hold()
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "keyboard.lua")) as f:
            emu.call("load_script", name="keyboard", code=f.read())

    def hold(self, *keys):
        """Holds these keys and releases all others. Returns the matrix."""
        rows = [0] * len(self.ROWS)
        for key in keys:
            rows[self.PLACE[key][0]] |= self.PLACE[key][1]
        self.emu.call("write_memory", type="nesSpriteRam", address=0,
                      data=[byte for row in rows for byte in (row, 0, 0, 0)])
        return rows

    def press(self, *keys):
        """Presses keys together for a moment, modifiers first."""
        for n in (*range(1, len(keys) + 1), 0):
            self.hold(*keys[:n])
            self.emu.call("advance_frame", frames=3)

    def type(self, text):
        for char in text:
            self.press(*self.TYPE[char])


def drive_keyboard(emu):
    """Presses every key and some combinations, and checks what the ROM sees."""
    keyboard = Keyboard(emu)
    if len(keyboard.PLACE) != 72 or set(keyboard.PLACE) != set(KEY_CODES):
        raise TestFailure("the key tables of the test do not match")

    singles = [((key,), code) for key, code in KEY_CODES.items() if key != "stop"]
    count = 0
    emu.call("advance_frame", frames=10)    # start-up
    for keys, code in singles + KEY_COMBINATIONS:
        # modifiers go first, as on a real keyboard
        for n in range(1, len(keys) + 1):
            rows = keyboard.hold(*keys[:n])
            emu.call("advance_frame", frames=3)
        name = "+".join(keys)

        seen = read_label(emu, "kbd_rows", len(rows))
        if seen != rows:
            raise TestFailure(f"{name}: matrix is {bytes(seen).hex(chr(32))}, "
                              f"expected {bytes(rows).hex(chr(32))}")

        if code is not None:
            count += 1
        seen_count = read_label(emu, "k_count")[0]
        seen_code = read_label(emu, "k_code")[0]
        if seen_count != count & 0xFF or (code is not None and seen_code != ord(code)):
            raise TestFailure(f"{name}: key {seen_count} with code ${seen_code:02X}, expected key "
                              f"{count & 0xFF}" + (f" with code ${ord(code):02X}" if code else ""))
        keyboard.hold()
        emu.call("advance_frame", frames=2)
    keyboard.press("stop")
    return f"{len(singles) + 1} keys and {len(KEY_COMBINATIONS)} combinations"


def drive_kkbd(emu):
    """Types on both screens of ktests/kkbd.a65, which prints what it receives."""
    keyboard = Keyboard(emu)

    def expect(number, line):
        rows, reverse = console(emu)
        # the cursor blinks behind the text
        compare(f"screen {number}", rows, [number, line] + [""] * (CON_ROWS - 2))
        reverse[1].discard(len(line))
        compare("reverse part", reverse, [set()] * CON_ROWS)

    expect("1", ":")
    keyboard.type("Hello, World?\x08! (#1)")
    expect("1", ":Hello, World! (#1)")
    keyboard.press("f8")
    expect("2", ":")
    keyboard.type("two")
    expect("2", ":two")
    keyboard.press("f8")
    expect("1", ":Hello, World! (#1)")

    # 50 ticks per second: one key at once, more after 25 ticks and then every 3
    keyboard.hold("x")
    emu.call("advance_frame", frames=20)
    if (count := console(emu, 0)[0][1].count("x")) != 1:
        raise TestFailure(f"{count} keys before the key repeat starts, expected 1")
    emu.call("advance_frame", frames=40)
    keyboard.hold()
    if not 7 <= (count := console(emu)[0][1].count("x")) <= 10:
        raise TestFailure(f"{count} keys after repeating for half a second")
    keyboard.type(count * "\x08" + "y")
    expect("1", ":Hello, World! (#1)y")
    keyboard.press("stop")
    return "two screens"


STACKFILL, STACKSIZE = 0xA7, 128    # ktests/ktestlib.i65 and config.i65


def fill_stacks(emu):
    """Fills what is free of the stack page while the system runs, see free_stacks.

    The emulator can pause inside of an instruction, when it has written a byte
    but not yet changed SP. So the byte at the stack pointer is left alone."""
    current = emu.call("get_emulator_state")["cpu"]["SP"]
    thread = read_label(emu, "actThread")[0]
    saved = read_label(emu, "threadTab", 8 * 5)[thread + 2]     # TH_SP in kernel/env.a65
    in_kernel = current >= STACKSIZE
    for start, pointer in ((0, saved if in_kernel else current),
                           (STACKSIZE, current if in_kernel else read_label(emu, "SSP")[0])):
        emu.call("write_memory", type="nesInternalRam", address=0x100 + start,
                 data=[STACKFILL] * (pointer - start))


def free_stacks(emu):
    """How much of the stack page was never used since it was filled."""
    page = emu.call("read_memory", address=0x100, length=256, type="nesInternalRam",
                    format="bytes")["bytes"]
    threads, system = (next((n for n, byte in enumerate(part) if byte != STACKFILL), len(part))
                       for part in (page[:STACKSIZE], page[STACKSIZE:]))
    text = f"free stack: threads {threads}, system {system}"
    if min(threads, system) == 0:
        raise TestFailure("stack overflow, " + text)
    return ", " + text

# Commands that fail on the read-only ROM file system, or with missing files
FILE_COMMANDS = ["type x", "del x", "chkdsk", "rename x y", "b x", "copycon x", "copy x y",
                 "mkdir x", "rmdir x", "x", "x | y", "x > y", "format a:x"]


# parameters of the color command, background, text. The last one is the default
COLORS = [("green", 0x0F, 0x2A), ("BLUE", 0x01, 0x30), ("2c", 0x0F, 0x2C), ("3A 01", 0x01, 0x3A),
          ("amber", 0x0F, 0x27)]


def palette(emu):
    """The background palette that the console uses."""
    return emu.call("read_memory", address=0, length=4, type="nesPaletteRam", format="bytes")["bytes"]


def read_options(rom):
    """What the Makefile has put into geckos.nes: its features in order, and the size of drive b:."""
    with open(os.path.join(os.path.dirname(os.path.dirname(rom)), "options")) as f:
        features, sizes = f.read().splitlines()
    return features.split(), int(dict(part.split("=") for part in sizes.split())["DISKRAM"])


def run_geckos(emu, rom):
    """Types commands into the shells of geckos.nes."""
    features, disk_limit = read_options(rom)
    programs = [name for name in features if name not in ("disk", "shell2")]
    shells = ["0E shell", "1C shell"][:1 + ("shell2" in features)]
    # nothing may depend on RAM that happens to be zero; the first 2K of the
    # RAM banks of the tasks has their stacks and all of their data
    for bank in range(min(3, ram_size(rom) // 8192)):
        emu.call("write_memory", type=ram_type(rom), address=bank * 8192, data=[0xA5] * 2048)
    keyboard = Keyboard(emu)
    title = ["SHELL V1.3", "(C) 1990-97 BY A.FACHAT"]

    def output(command=None, frames=60):
        """Types a command, returns what is printed after it. There has to be a new prompt."""
        if command is not None:
            keyboard.type(command + "\r")
        rows = [row for row in console(emu, frames)[0] if row]
        if not rows or rows[-1] != "#":
            raise TestFailure(f"no prompt after {command!r}, the last row is {rows[-1:]}")
        prompts = [n for n, row in enumerate(rows[:-1]) if row.startswith("#")]
        if command is None or not prompts:
            return rows[:-1]
        return [rows[prompts[-1]][1:]] + rows[prompts[-1] + 1:-1]

    def expect(command, *lines, frames=60):
        if (seen := output(command, frames)) != list(lines):
            raise TestFailure(f"{command!r} prints {seen}, expected {list(lines)}")

    def tasks(command_task):
        """The task list, which also shows that the shell of this screen is active."""
        rows = output("info")
        if rows[1] != "PID Name     ST   Th En Pa Me" or len(rows) != 4 + 2 * len(shells):
            raise TestFailure(f"info prints {rows}")
        if [row[:9].strip() for row in rows[2::2]] != ["00 fsrom", *shells]:
            raise TestFailure(f"wrong tasks: {rows}")
        if [row[5:9] == "RUN " for row in rows[3::2]] != [n == command_task for n in range(1 + len(shells))]:
            raise TestFailure(f"wrong task is active: {rows}")

    expect(None, *title)
    fill_stacks(emu)
    if "HELP" not in " ".join(output("help")[1:]).replace(" ", ""):
        raise TestFailure("help prints no list of commands")
    tasks(1)
    expect("foo", "foo", " ?")
    # The console sends the line with the cursor. The shell skips the prompt.
    keyboard.type("bax")
    keyboard.press("left")
    expect("r", "bar", " ?")
    for _ in range(6):
        keyboard.press("up")
    keyboard.type("\r")
    console(emu)
    keyboard.type("z")      # the new prompt is where that of the next line was
    if (seen := [row for row in console(emu)[0] if row][-5:]) != ["#foo", " ?", "#zar", " ?", "#"]:
        raise TestFailure(f"RETURN in an old line prints {seen}")
    keyboard.type("\r")
    output("dir")       # the cursor goes back to the end of the screen
    # ROM file system and lib6502 programs
    if "readme" not in " ".join(output("dir")):
        raise TestFailure("dir did not list readme")
    expect("type readme", "type readme", "GeckOS for the NES (drive a:)")
    listing = ["rom", "readme", *programs]
    if "ls" in programs:
        expect("ls", "ls", *listing, frames=120)
        # one line for each file, with its size in 10 columns
        build = os.path.dirname(os.path.dirname(rom))
        paths = [os.path.join(os.path.dirname(__file__), "..", "romfs", "readme"),
                 *(os.path.join(build, "romfs", name) for name in programs)]
        expect("ls -l", "ls -l", "rom", *(f"{os.path.getsize(path):9} {name}"
               for path, name in zip(paths, listing[1:])), frames=180)
        # STOP while a program is loaded does nothing
        keyboard.type("ls\r")
        keyboard.press("stop")
        if (seen := [row for row in console(emu, 180)[0] if row][-len(listing) - 1:]) != [*listing, "#"]:
            raise TestFailure(f"STOP while ls is loaded prints {seen}")
    readme = "GeckOS for the NES (drive a:)"
    if "cat" in programs:
        if readme not in "".join(output("cat readme", frames=120)):
            raise TestFailure("cat readme did not print the readme")
        if ram_size(rom) != 32768 or len(shells) == 1:
            expect("cat readme | cat", "cat readme | cat", readme, frames=240)
        elif output("cat readme | cat", frames=240)[-1] != " ?":    # no task is left for the second program
            raise TestFailure("a pipe without a free task shows no error")
    # All that are included have to start
    for name, command, answer in (
            ("ps", "ps", "fsrom"), ("rm", "rm readme", "WRITE PROTECTED"), ("mv", "mv readme x", "WRITE PROTECTED"),
            ("cp", "cp readme a:x", "WRITE PROTECTED"), ("kill", "a:kill 5", "Illegal PID"), ("more", "more readme", readme),
            ("wc", "wc readme", "1 6 30 readme"), ("hexdump", "hexdump readme", "0000 4765636B"),
            ("lsmem", "lsmem", f"0:{['1C', '2A'][len(shells) - 1]} lsmem")):
        if (answer in " ".join(output(command, frames=180))) != (name in programs):
            raise TestFailure(f"{command!r} does not fit to the features {features}")
    if "edit" in programs:
        keyboard.type("edit readme\r")
        if not console(emu, 240)[0][-1].endswith("F1 help"):
            raise TestFailure("edit does not start")
        keyboard.press("f7")
        console(emu, 60)
    for name, command, answer, end in (("lsh", *(("ps", "lsh") if "ps" in programs else ("pwd", "a:")), "exit"), ("lmon", "r", "NV1BDIZC", "x")):
        if name not in programs:
            continue
        # lsh is in two banks of the ROM, and runs ps as a child task
        keyboard.type(name + "\r")
        console(emu, 240)
        keyboard.type(command + "\r")
        if answer not in " ".join(console(emu, 240)[0]):
            raise TestFailure(f"{command} does not work in {name}")
        keyboard.type(end + "\r")
        console(emu, 120)
        tasks(1)
    if "color" in programs:
        for parameters, background, text in COLORS:
            output(f"color {parameters}", frames=120)
            if (seen := palette(emu)) != [background, text, text, text]:
                raise TestFailure(f"color {parameters} sets {bytes(seen).hex(' ')}")
        for parameters in ("", "x", "amber x", "0d", "40", "127", "27 27", "27 0f 1"):
            if "Usage: color NAME" not in output(f"color {parameters}".strip(), frames=120):
                raise TestFailure(f"color {parameters} prints no usage")
            if palette(emu) != [0x0F, 0x27, 0x27, 0x27]:
                raise TestFailure(f"color {parameters} changes the colors")
    if "disk" in features:
        size = RamDisk(ram_size(rom), limit=disk_limit).blocks * 256
        expect("copy readme b:x", "copy readme b:x")
        if f"{size - 256} " not in " ".join(seen := output("dir b:")) + " ":
            raise TestFailure(f"dir b: prints {seen}, expected {size - 256} free bytes")
        expect("del b:x", "del b:x")
    else:
        for command in ("dir b:", "ls > b:x", "copy readme b:x", "del b:x"):
            if not output(command, frames=120)[-1].endswith(" ?"):
                raise TestFailure(f"{command} works without a drive b:")
    streams = output("getstr")
    for command in ["frestr " + streams[-1].split("=")[-1], *FILE_COMMANDS]:
        output(command)
    # nothing may be left over
    if (seen := output("getstr")) != streams:
        raise TestFailure(f"streams are not free again: {seen}, before {streams}")
    output("frestr " + streams[-1].split("=")[-1])

    keyboard.press("f8")
    if len(shells) == 2:
        expect(None, *title)
        tasks(2)
    else:
        if any(rows := console(emu)[0]):
            raise TestFailure(f"without a second shell, its screen shows {rows}")
        keyboard.press("f8")
    for _ in range(10):
        output("logoff")
    tasks(len(shells))
    if len(shells) == 2:
        keyboard.press("f8")
        tasks(1)
    return (f"{len(shells)} shell{'s'[:len(shells) - 1]}, " +
            (f"drive b: with {size // 1024} KB, " if "disk" in features else "") +
            (" ".join(programs) or "no programs") + free_stacks(emu))


class Shell:
    """Types commands and waits until they are done."""

    def __init__(self, emu):
        self.emu = emu
        self.keyboard = Keyboard(emu)
        self.prompt("the start")
        self.run("dir b:")      # waits until the drive is ready

    def prompt(self, what, frames=1800):
        for _ in range(0, frames, 10):
            rows = [row for row in console(self.emu, 10)[0] if row]
            if rows and rows[-1] == "#":
                # the console draws the row with the cursor before the others
                return [row for row in console(self.emu, 15)[0] if row]
        raise TestFailure(f"no prompt after {what}, the last rows are {rows[-3:]}")

    def run(self, command, *expected):
        """The rows from that of the command to the new prompt."""
        self.keyboard.type(command + "\r")
        rows = self.prompt(command)
        start = max((n for n, row in enumerate(rows[:-1]) if row.startswith("#")), default=0)
        rows = [rows[start][1:], *rows[start + 1:-1]]
        if expected and rows != [command + expected[0], *expected[1:]]:
            raise TestFailure(f"{command!r} prints {rows}, expected {expected}")
        return rows

    def fails(self, command):
        # commands of the shell print this in the same row, others in a new one
        if "".join(rows := self.run(command)) != command + " ?":
            raise TestFailure(f"{command!r} prints {rows}, expected an error")


class Editor:
    """Uses the program edit, and knows what has to be on the screen and in the file."""

    ROWS = 27
    STATUS = 31

    def __init__(self, shell, name, text=None, eol="\r\n"):
        self.emu, self.keyboard, self.shell = shell.emu, shell.keyboard, shell
        self.text, self.eol, self.name = text or "", eol, name
        self.pos, self.want, self.cut, self.changed = 0, None, "", False
        self.keyboard.type(f"edit {name}".strip() + "\r")
        self.wait("New file" if name and text is None else self.status())

    def status(self):
        mark = " * " if self.changed else "   "
        return f"{self.name or '(no name)':21}{mark}F1 help"

    def wait(self, status):
        """Waits until this is in the status row."""
        for _ in range(180):
            rows, reverse = console(self.emu, 10)
            if rows[-1] == status and set(range(self.STATUS - 1)) <= reverse[-1]:
                return
        raise TestFailure(f"the status of edit is {rows[-1]!r}, expected {status!r}")

    @classmethod
    def load(cls, data):
        """The text of a file, and its line ends."""
        text = data.decode("latin-1")
        first = min((text.find(c) for c in "\r\n" if c in text), default=None)
        eol = "\r\n" if first is None or text[first:first + 2] == "\r\n" else text[first]
        return text.replace("\r\n", "\n").replace("\r", "\n"), eol

    def data(self):
        return self.text.replace("\n", self.eol).encode("latin-1")

    def layout(self):
        """The start of each row, and the end of the text."""
        starts, start = [], 0
        for line in self.text.split("\n"):
            starts += range(start, start + len(line) + 1, CON_COLS)
            start += len(line) + 1
        return starts, start

    def key(self, *keys):
        """Presses a key, and does the same with the text here."""
        self.keyboard.press(*keys)
        starts, end = self.layout()
        row = max(n for n, start in enumerate(starts) if start <= self.pos)
        line = self.text.rfind("\n", 0, self.pos) + 1
        line_end = (self.text + "\n").find("\n", self.pos)
        steps = {"up": -1, "down": 1, "f5": 1 - self.ROWS, "f6": self.ROWS - 1}
        before = self.text
        if keys[0] in steps:
            if self.want is None:
                self.want = self.pos - starts[row]
            row = min(max(row + steps[keys[0]], 0), len(starts) - 1)
            last = (starts + [end])[row + 1] - 1
            self.pos = min(starts[row] + self.want, last)
            return
        self.want = None
        if keys == ("left",):
            self.pos = max(self.pos - 1, 0)
        elif keys == ("right",):
            self.pos = min(self.pos + 1, len(self.text))
        elif keys == ("clrhome",):
            self.pos = line
        elif keys == ("lshift", "clrhome"):
            self.pos = line_end
        elif keys == ("del",):
            if self.pos:
                self.pos -= 1
                self.text = self.text[:self.pos] + self.text[self.pos + 1:]
        elif keys == ("lshift", "del"):
            self.text = self.text[:self.pos] + self.text[self.pos + 1:]
        elif keys == ("f3",):
            if self.text[line:]:
                self.cut = self.text[line:line_end] + "\n"
                self.text = self.text[:line] + self.text[line_end + 1:]
            self.pos = line
        elif keys == ("f4",):
            if self.cut:
                self.text = self.text[:line] + self.cut + self.text[line:]
                self.pos = line + len(self.cut)
        else:
            char = {code: char for char, code in Keyboard.TYPE.items()}[keys].replace("\r", "\n")
            self.text = self.text[:self.pos] + char + self.text[self.pos:]
            self.pos += 1
        self.changed |= self.text != before

    def type(self, text):
        for char in text:
            self.key(*Keyboard.TYPE[char])

    def check(self, what):
        """Compares the screen. Only the editor knows its first row, so all are tried."""
        self.wait(self.status())
        for _ in range(60):         # a new page takes a moment
            if self.matches():
                return
        raise TestFailure(f"the screen of edit is wrong after {what}, cursor at {self.pos}, "
                          f"text {self.text!r}")

    def matches(self):
        rows, reverse = console(self.emu, 5)
        starts, end = self.layout()
        cursor = max(n for n, start in enumerate(starts) if start <= self.pos)
        shown = []
        for start, stop in zip(starts, starts[1:] + [end]):
            row = self.text[start:stop].rstrip("\n")
            plain = "".join(c if " " <= c < "\x7f" else "?" if c >= "\x7f" else chr(ord(c) + 64) for c in row)
            shown.append((plain.rstrip(), {n for n, c in enumerate(row) if not " " <= c < "\x7f"}))
        for top in range(max(cursor - self.ROWS + 1, 0), cursor + 1):
            expected = (shown[top:] + [("", set())] * self.ROWS)[:self.ROWS]
            seen = list(zip(rows, (set(r) for r in reverse)))[:self.ROWS]
            for part in (expected, seen):       # the cursor blinks
                n, cell = cursor - top, self.pos - starts[cursor]
                part[n] = (part[n][0], part[n][1] - {cell})
            if seen == expected:
                return True
        return False

    def save(self, status="Saved"):
        self.keyboard.press("f2")
        self.wait(status)
        self.changed = self.changed and status != "Saved"

    def ask(self, question, *keys):
        self.wait(question)
        for key in keys:
            self.keyboard.press(key)

    def quit(self, *keys):
        self.keyboard.press(*(keys or ("f7",)))
        if self.changed:
            self.ask("Save the changes? y/n", "n")
        self.shell.prompt("the end of edit")


def edit_files(shell, files, check):
    """Tests the program edit on drive b:."""
    # A new file
    editor = Editor(shell, "b:text")
    editor.type("Hello, World!\r\rThis line is longer than the screen of the NES.\rend")
    editor.check("typing")
    editor.save()
    editor.quit()
    files["text"] = editor.data()
    check("edit with a new file")
    shell.run("cat b:text", "", "Hello, World!", "This line is longer than the scr", "een of the NES.", "end")

    # Random keys, the same each time
    rand = random.Random(6502)
    moves = [("left",), ("right",), ("up",), ("down",), ("clrhome",), ("lshift", "clrhome"), ("f5",), ("f6",)]
    changes = [("return",), ("del",), ("lshift", "del"), ("f3",), ("f4",), ("space",)]
    editor = Editor(shell, "b:text", *Editor.load(files["text"]))
    for part in range(60):
        done = []
        for _ in range(8):
            kind = rand.random()
            keys = [rand.choice(moves if kind < 0.4 else changes)] if kind < 0.75 else \
                [Keyboard.TYPE[c] for c in "some words "[:rand.randrange(12)]]
            for key in keys:
                editor.key(*key)
            done += keys
        editor.check(done)
    editor.save()
    editor.key("left")      # "Saved" stays until the next key
    editor.check("saving")
    files["text"] = editor.data()
    editor.type("not saved")
    editor.quit()
    check("edit with random keys")

    # Any bytes, and other line ends
    for name, data in (("f2000", content(2000)), ("readme", None)):
        shell.run(f"copy {name} b:other", "")
        if data is None:
            with open(os.path.join(os.path.dirname(__file__), "..", "romfs", "readme"), "rb") as f:
                data = f.read()
        editor = Editor(shell, "b:other", *Editor.load(data))
        editor.check("the start")
        for key in ("f6", "f6", "down", "f5"):
            editor.key(key)
            editor.check(key)
        editor.key("return")
        editor.save()
        editor.quit()
        files["other"] = editor.data()
        check(f"edit with {name}")
        shell.run("rm b:other", "")
        del files["other"]

    # Names, and all that can go wrong
    editor = Editor(shell, "")
    editor.type("one")
    editor.keyboard.press("f2")
    editor.ask("Save as:")
    editor.keyboard.type("b:texx\x08t\r")
    editor.ask("Replace this file? y/n", "n")
    editor.keyboard.press("ctrl", "w")
    editor.ask("Save as:")
    editor.keyboard.type("b:one\r")
    editor.wait("Saved")
    editor.name, editor.changed = "b:one", False
    editor.key("left")
    editor.check("saving with a name")
    files["one"] = b"one"
    check("edit without a name")
    editor.type("2")
    for name, error in (("a:one", "The drive is read-only"), ("b:edit.TMP", "This name is not possible"),
                        ("b:a?b", "This name is not possible"), ("b:1234567890123456", "This name is not possible")):
        editor.keyboard.press("ctrl", "w")
        editor.ask("Save as:")
        editor.keyboard.type(name + "\r")
        editor.wait(error)
        check(f"saving as {name}")
    editor.key("left")
    editor.check("errors")
    editor.keyboard.press("f1")
    if not any("this help" in row for row in console(shell.emu)[0]):
        raise TestFailure("edit shows no help")
    editor.keyboard.press("space")
    editor.check("the help")
    editor.quit("stop")
    shell.run("copy b:one b:two", "")       # the shell does not see that STOP
    files["two"] = b"one"
    check("leaving edit without saving")
    shell.run("cd b:", "")
    editor = Editor(shell, "one", "one")
    editor.key("return")
    editor.save()
    editor.quit()
    files["one"] = editor.data()
    check("edit after cd b:")
    shell.run("a:")
    shell.run("edit f8193", "", "f8193:The text is too large")
    shell.run("edit b:a?b", "", "b:a?b:This name is not possible")
    shell.run("edit a b", "", "Usage: edit [NAME]")
    for name in ("one", "two", "text"):
        shell.run(f"rm b:{name}", "")
        del files[name]
    check("removing the files of edit")


def kill_tasks(emu, shell):
    """Ends programs from the other shell. They have to free everything that they use."""
    def state():
        streams = shell.run("getstr")[-1]
        shell.run("frestr " + streams.split("=")[-1])
        zero_page = emu.call("read_memory", type="nesInternalRam", address=0x7C0, length=64,
                             format="bytes")["bytes"]        # LIBZMEM in config.i65
        locks = emu.call("read_memory", type="nesInternalRam", address=3, length=1,
                         format="bytes")["bytes"]            # zen+1 in libdef.a65
        return streams, zero_page, locks

    def other(command):
        """Runs a command in the other shell, which has it typed already."""
        shell.keyboard.press("f8")
        shell.keyboard.press("return")
        rows = shell.prompt(command)
        shell.keyboard.press("f8")
        return rows

    def prepare(command):
        shell.keyboard.press("f8")
        shell.prompt("F8")
        shell.keyboard.type(command)
        shell.keyboard.press("f8")
        shell.prompt("F8")

    def check(what):
        shell.prompt(what)
        if (seen := state()) != before:
            raise TestFailure(f"after {what} there is {seen}, before {before}")
        shell.run("ls readme", "", "rom", "readme")

    shell.run("ls readme", "", "rom", "readme")
    before = state()
    for n in range(8):
        prepare("kill 2a 0")
        shell.keyboard.type("hold\r")
        emu.call("advance_frame", frames=90 + 7 * n)
        other("KILL")
        check("KILL of hold")
    for n in range(6):
        prepare("kill 2a 0")
        shell.keyboard.type("edit\r")
        emu.call("advance_frame", frames=1 + 6 * n)
        other("KILL")
        check("KILL of a program that is loaded")
    prepare("kill 2a 0")
    shell.keyboard.type("lmon\r")      # it has its own signal mask
    emu.call("advance_frame", frames=150)
    other("KILL")
    check("KILL of lmon")
    for n in range(6):
        shell.keyboard.type("hold\r")
        emu.call("advance_frame", frames=90 + 7 * n)
        shell.keyboard.press("stop")
        check("STOP")

    # The program kill. The shell has a KILL command, and a drive in front of the name avoids that
    for command in ("a:kill 2a", "a:kill -9 2a", "a:kill -BRK 2a", "a:kill -SUSPEND 2a\ra:kill 2a"):
        # hold could be suspended while it has the send buffer, which kill needs too
        shell.keyboard.type("cat\r" if "SUSPEND" in command else "hold\r")
        emu.call("advance_frame", frames=100)
        shell.keyboard.press("f8")
        for part in command.split("\r"):
            shell.prompt("F8")
            shell.run(part, "")
        shell.keyboard.press("f8")
        check(command)
    for command, error in (("a:kill", "Usage: kill [signal] PID"), ("a:kill 5", "Illegal PID: 5"),
                           ("a:kill ff", "Illegal PID: ff"), ("a:kill 2b", "Illegal PID: 2b"),
                           ("a:kill 38", "Illegal PID: 38"), ("a:kill -x 2a", "Illegal signal: -x")):
        if error not in (rows := shell.run(command)):
            raise TestFailure(f"{command!r} prints {rows}, expected {error!r}")


def console_rows(text):
    """The rows that the console makes of a text. It goes to the next row after column 32."""
    rows, column = [""], 0
    for char in text:
        if char == "\r":
            column = 0
        elif char == "\n":
            rows.append("")
        else:
            rows[-1] = rows[-1][:column].ljust(column) + char + rows[-1][column + 1:]
            column += 1
            if column == CON_COLS:
                rows.append("")
                column = 0
    return [row.rstrip() for row in rows]


def filter_texts():
    """Files for more, wc and hexdump."""
    lines = [f"{n} " + "word " * (n % 9) + "x" * (n % 5) for n in range(70)]
    lines[10], lines[11], lines[40] = "y" * CON_COLS, "z" * (CON_COLS + 5), ""
    # the last LF of the first page is the last byte of the buffer with 128 bytes
    page = ["ab"] * 26 + ["c" * 22] + ["more"] * 30     # 26 * 4 + 24 = 128
    return {"text": "\r\n".join(lines) + "\r\n", "page": "\r\n".join(page) + "\r\n",
            "cr": "one\rtwo three\r", "open": "a  bc\td\n\nend", "none": ""}


def hexdump(data, width):
    """What hexdump prints, in the short form for the console or with 16 bytes in a row."""
    text = ""
    for start in range(0, len(data), width):
        row = data[start:start + width]
        printed = "".join(chr(byte & 127) if 32 <= byte & 127 < 127 else "." for byte in row)
        if width == 8:
            values = " ".join(row[n:n + 4].hex().ljust(8) for n in (0, 4))
            text += f"{start:04X} {values}".upper() + f" {printed}\r\n"
        else:
            values = "".join(f" {byte:02X}" for byte in row).ljust(48)
            text += f".{start:04X}{values}  {printed}\r\n"
    return text.encode()


def filter_programs(emu, shell, files, check, size):
    """more, wc and hexdump with the files of filter_texts on drive b:."""
    texts = filter_texts()

    def count(text):
        lines = text.replace("\r\n", "\n").replace("\r", "\n").count("\n")
        return lines, len(text.split()), len(text)

    def numbers(values):
        return "".join(f" {value}" for value in values)

    for name, text in texts.items():
        shell.run(f"wc b:{name}", "", f"{numbers(count(text))} b:{name}")
    names = ["cr", "open", "cr", "text"]
    shell.run("wc " + " ".join(f"b:{name}" for name in names), "",
              *(f"{numbers(count(texts[name]))} b:{name}" for name in names),
              numbers(sum(values) for values in zip(*(count(texts[name]) for name in names))))
    shell.run("cat b:text | wc", "", numbers(count(texts["text"])))
    shell.run("wc b:no", "", "b:no:FILE NOT FOUND")

    for option, width in (("", 8), ("-l ", 16)):
        for length in (257, 3000 if size > 65536 else 512):     # the drive has only 8 KB with 64 KB
            name, data = f"f{length}", content(length)
            shell.run(f"hexdump {option}{name} > b:hex", "")
            files["hex"] = hexdump(data, width)
            check(f"hexdump {option}{name}")
            shell.run("rm b:hex", "")
            del files["hex"]
    rows = [row.rstrip() for row in hexdump(content(63), 8).decode().splitlines()]
    shell.run("hexdump f63", "", *rows)
    seen = console(emu)[0]
    if seen[(start := seen.index(rows[0])):start + len(rows)] != rows:      # with 32 columns it skips rows
        raise TestFailure(f"hexdump f63 has empty rows: {seen}")

    def page(what):
        """Waits for the prompt of more, returns the rows above it."""
        for _ in range(60):
            rows = console(emu, 10)[0]
            if rows[-1] == "<PRESS KEY>":
                return console(emu, 15)[0][:-1]     # as in Shell.prompt
        raise TestFailure(f"{what}: more does not wait, the last rows are {rows[-3:]}")

    page_size = CON_ROWS - 1
    for command, name in (("more b:text", "text"), ("more b:page", "page"), ("cat b:text | more", "text")):
        rows = console_rows(texts[name])
        shell.keyboard.type(command + "\r")
        for start in range(0, len(rows) - page_size, page_size):
            if (seen := page(command)) != rows[start:start + page_size]:
                raise TestFailure(f"{command!r} shows {seen}, expected {rows[start:start + page_size]}")
            shell.keyboard.press("space" if start else "return")
        seen = shell.prompt(command)
        rest = [row for row in rows[start + page_size:] if row]
        if rest and seen[-len(rest) - 1:-1] != rest:
            raise TestFailure(f"{command!r} ends with {seen}, expected {rest}")
    # The shell has to get lines again. In the third case cat has ended before STOP
    for command, key in (("more b:text", "q"), ("more b:text", "stop"), ("cat b:cr | more -L 1", "stop"),
                         ("cat b:text | more", "q")):
        shell.keyboard.type(command + "\r")
        if command.endswith("1"):
            emu.call("advance_frame", frames=200)
        else:
            page(command)
        shell.keyboard.press(key)
        shell.prompt(key)
        shell.run("ls readme", "", "rom", "readme")
    shell.run("more readme", "", "GeckOS for the NES (drive a:)")
    shell.keyboard.type("more readme b:open\r")
    for name in ("readme", "b:open"):
        emu.call("advance_frame", frames=100)
        if (seen := [row for row in console(emu)[0] if row])[-1] != f"## NEXT FILE: {name}":
            raise TestFailure(f"more with two files shows {seen[-3:]}")
        shell.keyboard.press("space")
    shell.prompt("more")
    shell.run("more b:no", "", "b:no:FILE NOT FOUND")


def monitor_programs(emu, shell, files, check, disk_size):
    """lsmem and lmon. Nothing may be longer than a row of the console."""
    def output(command, title):
        """The rows behind a title. Some start with a #, so Shell.run can not find them."""
        shell.keyboard.type(command + "\r")
        rows = shell.prompt(command)
        if title not in rows:
            raise TestFailure(f"{command!r} prints {rows}, expected {title!r}")
        return rows[rows.index(title) + 1:-1]

    number = lambda text: int(text, 16)
    *chain, task = output("lsmem -c", "Memory chain")[1:]
    if task != "0:2A lsmem":
        raise TestFailure(f"lsmem -c ends with {task!r}")
    blocks = []
    for n, row in enumerate(chain):
        index, address, following, block, size, *owner = row.split()
        if number(index) != n or number(block) != number(address) + 8 or owner[0] not in ("2A", "-"):
            raise TestFailure(f"lsmem -c prints {row!r}")
        blocks.append((number(address), number(size), "0" if owner[0] == "2A" else "-"))
        if (end := number(block) + number(size)) != (0x8000 if following == "FFFF" else number(following)):
            raise TestFailure(f"the block in {row!r} ends at {end:04X}")

    stats = output("lsmem", "Memory statistics")[1:-1]
    used = [size for _, size, owner in blocks if owner == "0"]
    zero_page = number(stats[0].split()[1])
    if stats[0] != f"0 {zero_page:02X} {len(used):02X} {min(used):04X} {max(used):04X} {sum(used):04X}":
        raise TestFailure(f"lsmem prints {stats}, the blocks are {blocks}")

    def char(page):
        """A page is part of the first block that does not end before it."""
        if page < blocks[0][0] >> 8:
            return "#"
        return next((owner for address, size, owner in blocks if page <= (address + size) >> 8), "#")

    def check_map(rows, what):
        text = ""
        for n, row in enumerate(rows):
            if not re.fullmatch(f"{n:X}0 [-#0]{{8}} [-#0]{{8}}", row):
                raise TestFailure(f"lsmem {what} prints {row!r} in row {n}")
            text += row[3:].replace(" ", "")
        if len(text) != 256:
            raise TestFailure(f"lsmem {what} prints {len(rows)} rows")
        return text

    seen = check_map(output("lsmem -m", "Memory map (approx. per block)")[:-1], "-m")
    if seen != (expected := "".join(map(char, range(256)))):
        raise TestFailure(f"lsmem -m prints {seen}, expected {expected}")
    if (seen := check_map(output("lsmem -z", "Zeropage map (per byte)")[:-1], "-z").count("0")) != zero_page:
        raise TestFailure(f"lsmem -z shows {seen} bytes of the zero page, lsmem {zero_page}")

    def monitor(command, *expected, key=None):
        """Types a command, and compares what is between it and the next prompt."""
        shell.keyboard.type(command + "\r")
        if key:
            emu.call("advance_frame", frames=100)
            shell.keyboard.press(key)
        before = None
        for _ in range(60):
            rows = [row for row in console(emu, 20)[0] if row]
            if rows[-1] == ">" and rows == before:      # other rows start with a > too
                break
            before = rows
        else:
            raise TestFailure(f"no prompt of lmon after {command!r}, the last rows are {rows[-3:]}")
        if not key and rows[-len(expected) - 1:-1] != list(expected):
            raise TestFailure(f"{command!r} in lmon prints {rows[-len(expected) - 3:-1]}, expected {expected}")

    monitor("lmon", "   PC  AC XR YR SP   NV1BDIZC", ">+0000 00 00 00 79  %00000000")
    shell.keyboard.press("stop")        # does nothing here, and must not end the output of M
    monitor("o 7c00 7c10 41", ">o 7c00 7c10 41")        # without the last address
    monitor(", 7c04 0 7f 80 c2\r", ">, 7c04 0 7f 80 c2", ">,7C08")
    monitor("m 7c00 7c0f", ">,7C00 41 41 41 41:AAAA", ">,7C04 00 7F 80 C2:.\x7f.B",
            ">,7C08 41 41 41 41:AAAA", ">,7C0C 41 41 41 41:AAAA")
    monitor("a 7c00 ldy (20),y", ">a 7c00 ldy (20),y ?")        # there is no such instruction
    monitor("a 7c00 lda #2a\rldx #1\rsta 7c10,x\rbne 7c09\rrts\r", ">;7C00 LDA #$2A", ">;7C02 LDX #$01",
            ">;7C04 STA $7C10,X", ">;7C07 BNE $7C09", ">;7C09 RTS", ">;7C0A")
    monitor("d 7c00 7c0a", ">;7C00 LDA #$2A", ">;7C02 LDX #$01", ">;7C04 STA $7C10,X", ">;7C07 BNE $7C09",
            ">;7C09 RTS")
    monitor("g 7c00", ">g 7c00")
    monitor("r", "   PC  AC XR YR SP   NV1BDIZC", ">+0000 2A 01 00 79  %00110000")
    monitor("b 7c11", ">,7C11 %00101010")
    monitor("=1000*3", "$0BB8,3000,0000101110111000")
    monitor("s \"b:x\" 7c00 7c10", ">s \"b:x\" 7c00 7c10 ?")       # lmon can not use files
    monitor("d e000 f000", key="stop")
    shell.run("x")
    # the same for COPY: the new file is complete when the prompt comes
    length = 8193 if disk_size > 65536 else 3000
    shell.keyboard.press("stop")
    shell.run(f"copy f{length} b:copy", "")
    files["copy"] = content(length)
    check("STOP before COPY")


def copy_files(emu, files, check, restart, size):
    """The program cp, on empty and on full drives."""
    total = RamDisk(size).blocks

    def start(**contents):
        """A new drive with these files."""
        image = RamDisk(size)
        files.clear()
        for name, data in contents.items():
            files[name] = data
            image.add(name, data)
        return restart(image)

    shell = start(old=b"old")
    for n in (0, 1, 63, 64, 255, 256, 257, 512, 2000):
        shell.run(f"cp f{n} b:x", "")
        files["x"] = content(n)
        shell.run("cp b:x b:y", "")
        files["y"] = content(n)
        check(f"cp with {n} bytes")
        shell.run("rm b:x b:y", "")
        del files["x"], files["y"]
    for command, *names in (("cp f1 b:", "f1"), ("cp f63 f64 b:", "f63", "f64"), ("cp a:f255 b:/", "f255")):
        shell.run(command, "")
        files.update((name, content(int(name[1:]))) for name in names)
        check(command)
    shell.run("cd b:", "")
    shell.run("cp f63 here", "")
    files["here"] = content(63)
    check("cp after cd b:")
    shell.run("a:")

    usage = ("", "Usage:", " cp [-f] source target", " cp [-f] source... drive:")
    for command in ("cp", "cp f1", "cp -f", "cp -f f1", "cp -x f1 b:x", "cp f1 f63 b:x"):
        shell.run(command, *usage)
    for command, *lines in (
            ("cp f512 b:old", "b:old:FILE EXISTS"), ("cp b:old b:OLD", "b:OLD:FILE EXISTS"),
            ("cp none b:x", "none:FILE NOT FOUND"), ("cp f1 a:x", "a:x:WRITE PROTECTED"),
            ("cp -f f1 a:x", "a:x:WRITE PROTECTED"), ("cp f1 b:a?b", "b:a?b:ILLEGAL FILE NAME"),
            ("cp f1 x:y", "x:y:ILLEGAL DEVICE NUMBER"),
            ("cp f1 b:1234567890123456", "b:1234567890123456:FILE NAME TOO", " LONG")):
        shell.run(command, "", *lines)
    check("cp with errors")
    # goes on after an error
    shell.run("cp f1 none f2000 b:", "", "b:f1:FILE EXISTS", "none:FILE NOT FOUND")
    files["f2000"] = content(2000)
    check("cp with errors in between")

    shell.run("cp -f f512 b:old", "")
    files["old"] = content(512)
    shell.run("cp -f f257 b:new", "")
    files["new"] = content(257)
    shell.run("cp -f b:new b:new", "")
    shell.run("cp -f f1 f0 b:", "")
    files["f0"] = b""
    check("cp -f")
    shell.run("cp f64 b:cp.tmp", "")
    files["cp.tmp"] = content(64)
    shell.run("cp -f f1 b:CP.tmp", "", "b:CP.tmp:ILLEGAL FILE NAME")
    check("cp -f to its own file")
    shell.run("cp -f f1 b:new", "")     # replaces the file of a cp that did not end
    files["new"] = content(1)
    del files["cp.tmp"]
    check("cp -f with an old cp.tmp")

    # A command can have 32 characters in the console, but more in a script
    long = "b:" + "z" * 65
    shell = start(script=f"cp f1 {long}\r\ncp f1 b:ok\r\n".encode())
    seen = "".join(shell.run("lsh b:script"))
    if f"{long[:63]}:FILE NAME TOO LONG" not in seen:
        raise TestFailure(f"cp with a very long name prints {seen!r}")
    files["ok"] = content(1)
    check("cp in a script")

    # STOP deletes the copy, KILL leaves it
    length = 8193 if total > 100 else 3000
    shell = start(old=b"old")
    for command in (f"cp f{length} b:x", f"cp -f f{length} b:old"):
        for frames in (90, 110, 150):
            shell.keyboard.type(command + "\r")
            emu.call("advance_frame", frames=frames)
            shell.keyboard.press("stop")
            shell.prompt("STOP")
            check(f"STOP of {command}")
    shell.keyboard.press("f8")
    shell.prompt("F8")
    shell.keyboard.type("kill 2a 0")
    shell.keyboard.press("f8")
    shell.prompt("F8")
    shell.keyboard.type(f"cp -f f{length} b:old\r")
    emu.call("advance_frame", frames=150)
    shell.keyboard.press("f8")
    shell.keyboard.press("return")
    shell.prompt("KILL")
    shell.keyboard.press("f8")
    shell.prompt("F8")
    if "cp.tmp" not in " ".join(shell.run("ls b:")):
        raise TestFailure("KILL did not stop cp")
    shell.run(f"cp -f f{length} b:old", "")
    files["old"] = content(length)
    check("cp -f after KILL")

    # 11 blocks are free, and f3000 needs 12. Its end is in the stream when the disk is full
    fill = bytes(range(251)) * ((total - 12) * 256 // 251)
    shell = start(old=b"old", fill=fill)
    free = total - sum((len(data) + 255) // 256 for data in files.values())
    need = (len(content(3000)) + 255) // 256
    while free >= need:         # as the size of fill is not exact
        shell.run(f"cp f1 b:one{free}", "")
        files[f"one{free}"] = content(1)
        free -= 1
    shell.run("cp f3000 b:x", "", "b:x:DISK FULL")
    check("cp to a full disk")
    shell.run("cp -f f3000 b:old", "", "b:old:DISK FULL")
    check("cp -f to a full disk")
    shell.run("cp f3000 f2000 b:", "", "b:f3000:DISK FULL")
    files["f2000"] = content(2000)
    check("the next file fits")
    free -= 8
    for n in range(free):
        shell.run(f"cp f256 b:last{n}", "")
        files[f"last{n}"] = content(256)
    check("no free block")
    shell.run("cp f1 b:x", "", "b:x:DISK FULL")
    shell.run("cp f0 b:x", "")
    files["x"] = b""
    check("an empty file needs no block")


def run_disk(emu, rom):
    """Uses drive b: and compares its RAM with what has to be there."""
    size = ram_size(rom)
    files = {}      # what has to be on the drive
    small = [0, 1, 63, 64, 255, 256, 257, 512]
    total = RamDisk(size).blocks

    def blocks():
        return sum((len(data) + 255) // 256 for data in files.values())

    def disk():
        data = bytearray()
        for start in range(0, size, 65536):
            data += bytes(emu.call("read_memory", type="nesSaveRam", address=start, length=65536,
                                   format="bytes")["bytes"])
        return RamDisk(size, data)

    def check(what):
        # the prompt can come a moment before the last data is written
        for _ in range(12):
            if all(state != DS_NEW for _, state, *_ in disk().entries()):
                break
            emu.call("advance_frame", frames=5)
        seen, free = disk().check()
        if sorted(seen) != sorted(files):
            raise TestFailure(f"after {what}, the files are {sorted(seen)}, expected {sorted(files)}")
        for name, data in files.items():
            if seen[name] != data:
                raise TestFailure(f"after {what}, {name} with {len(seen[name])} bytes is not "
                                  f"the expected one with {len(data)}")
        if free != total - blocks():
            raise TestFailure(f"after {what}, {free} blocks are free, expected {total - blocks()}")

    def restart(image=None):
        if image:
            for start in range(0, len(image.data), 8192):
                emu.call("write_memory", type="nesSaveRam", address=image.start + start,
                         data=list(image.data[start:start + 8192]))
        emu.call("reset")
        return Shell(emu)

    def lines(*names):
        return ["disk", *names, f"{(total - blocks()) * 256:9} Bytes free."]

    # An empty drive, whatever was in the RAM. Nothing may depend on zeros
    for start in range(0, size, 8192):
        emu.call("write_memory", type="nesSaveRam", address=start, data=[0xA5] * 8192)
    shell = Shell(emu)
    check("the start")
    shell.run("ls b:", "", *lines())
    kill_tasks(emu, shell)

    # Contents
    for n in small:
        shell.run(f"copy f{n} b:C{n}", "")
        files[f"c{n}"] = content(n)
    check("copy")
    shell.run("ls -l b:", "", "disk", *(f"{n:9} c{n}" for n in small), lines()[-1])
    shell.run("ls b:c25?", "", *lines("c255", "c256", "c257"))
    for n in small:         # reading, also with a program instead of the shell
        shell.run(f"copy b:c{n} b:d{n}", "")
        files[f"d{n}"] = content(n)
        shell.run(f"rm b:c{n}", "")
        del files[f"c{n}"]
        shell.run(f"cat b:d{n} > b:e", "")
        files["e"] = content(n)
        check(f"copying {n} bytes")
        shell.run("rm b:e", "")
        del files["e"]
    check("rm")
    if total > 100:
        shell.run("copy f8193 b:big", "")
        shell.run("cat b:big > b:big2", "")
        files["big"] = files["big2"] = content(8193)
        check("copying 8193 bytes")

    # Names and errors. None of these may change anything
    streams = shell.run("getstr")[-1]
    shell.run("frestr " + streams.split("=")[-1])
    shell.fails("copy f1 b:d1")
    shell.fails("ls > b:d1")
    for name in ("b:1234567890123456", "b:a?b", "b:a*", "b:a/b", "a:x"):
        if not shell.run(f"copy f1 {name}")[-1].endswith("?"):
            raise TestFailure(f"copy to {name} works")
    shell.fails("type b:none")
    shell.fails("mkdir b:x")
    shell.run("rm b:none b:no2", "", "b:none:FILE NOT FOUND", "b:no2:FILE NOT FOUND")
    shell.run("rm readme", "", "readme:WRITE PROTECTED")
    shell.run("mv b:d1 b:d63", "", "b:d1:FILE EXISTS")
    shell.run("mv b:none b:x", "", "b:none:FILE NOT FOUND")
    shell.run("mv b:d1 a:x", "", "b:d1:ILLEGAL DRIVE NUMBER")
    check("commands that fail")
    if (seen := shell.run("getstr")[-1]) != streams:
        raise TestFailure(f"streams are not free again: {seen}, before {streams}")
    shell.run("frestr " + streams.split("=")[-1])
    shell.run("mv b:d1 b:123456789012345", "")
    files["123456789012345"] = files.pop("d1")
    shell.run("rename b:d63 b:r63", "")
    files["r63"] = files.pop("d63")
    check("mv and rename")

    # Overwrite and append
    for text in ("short", "x"):
        shell.run(f"over d512 {text}", "")
        files["d512"] = text.encode()
        check("overwriting")
    shell.run("over new text", "")
    files["new"] = b"text"
    shell.keyboard.type("lsh\r")
    shell.prompt("lsh")
    for n in (0, 1, 255, 257):
        for name in ("d0", "d255", "d256", "new2"):
            shell.keyboard.type(f"cat f{n} >> b:{name}\r")
            shell.prompt("lsh")
            files[name] = files.get(name, b"") + content(n)
        check(f"appending {n} bytes")
    # b: as the current drive, programs are still on a:
    for command, line in (("set ab=cd", "#set ab=cd"), ("lsenv", "ab=cd"), ("cd b:", "#cd b:"),
                          ("pwd", "b:#"), ("cat new", "text#"), ("cd a:", "text#cd a:"), ("pwd", "a:#")):
        shell.keyboard.type(command + "\r")
        rows = [row for row in console(emu, 240)[0] if row]
        if line not in (rows[-1], rows[-2]):
            raise TestFailure(f"{command!r} in lsh prints {rows[-3:]}, expected {line!r}")
    shell.keyboard.type("\rexit\r")
    shell.prompt("exit")

    # The same with the first shell
    shell.run("cd b:", "")
    shell.run("ls new", "", *lines("new"))
    shell.run("cat new > new3", "")
    files["new3"] = b"text"
    shell.run("cat new3", "", "text")
    shell.fails("none")
    shell.run("ls a:readme", "", "rom", "readme")
    check("cd b:")
    shell.run("a:")
    shell.run("ls readme", "", "rom", "readme")

    # A reset, and a write that did not end
    shell = restart()
    check("a reset")
    shell.keyboard.type("copycon b:cut\r")
    console(emu)
    shell.keyboard.type("lost\r")
    console(emu)
    states = {name: state for _, state, name, _, _ in disk().entries()}
    if states.get("cut") != DS_NEW:
        raise TestFailure(f"copycon has not made a file: {states}")
    shell.keyboard.press("f8")
    other = shell.prompt("F8")
    for command in ("type b:cut", "del b:cut", "rename b:cut b:x", "copy f1 b:cut", "format b:x"):
        shell.fails(command)
    shell.run("edit b:cut", "", "b:cut:The file is in use")
    shell = restart()
    check("a reset while writing")

    # The emulator keeps the RAM in a file
    emu.call("load_rom", path=winpath(os.path.join(os.path.dirname(rom), "..", "boot.nes")), paused=True)
    emu.call("load_rom", path=winpath(rom), paused=True)
    shell = Shell(emu)
    check("loading the ROM again")

    # Both shells at the same time
    shell.run("format b:x", "")
    files.clear()
    check("format")
    edit_files(shell, files, check)     # needs space for two copies of a file
    shell.keyboard.type("copy f3000 b:one\r")
    shell.keyboard.press("f8")
    shell.keyboard.type("copy f3000 b:two\r")
    shell.prompt("copy")
    shell.keyboard.press("f8")
    shell.prompt("copy")
    files["one"] = files["two"] = content(3000)
    check("copying with both shells")

    # As much text as possible
    shell.run("rm b:one b:two", "")
    files.clear()
    editor = Editor(shell, "b:max")
    editor.type("a line of 31 characters, and LF")
    editor.key("f3")
    while (status := console(emu, 40)[0][-1]) != "The text is too large":
        editor.key("f4")
    capacity = len(editor.text) - 32        # the last one was not inserted
    editor.text, editor.pos = editor.text[:capacity], capacity
    editor.save()
    editor.key("up")
    editor.check("filling the memory")
    editor.quit()
    files["max"] = editor.data()
    check("saving a large text")
    editor = Editor(shell, "b:max", *Editor.load(files["max"]))
    editor.check("loading a large text")
    editor.quit()
    shell.run("rm b:max", "")
    files.clear()

    # STOP gives the prompt back, and the copy goes on
    if total > 100:
        shell.keyboard.type("copy f8193 b:long\r")
        shell.keyboard.press("stop")
        shell.prompt("STOP")
        if DS_NEW not in [state for _, state, *_ in disk().entries()]:
            raise TestFailure("the prompt did not come before the end of the copy")
        files["long"] = content(8193)
        emu.call("advance_frame", frames=600)
        check("STOP while copying")

    copy_files(emu, files, check, restart, size)

    image = RamDisk(size)
    files.clear()
    for name, text in filter_texts().items():
        files[name] = text.encode()
        image.add(name, files[name])
    shell = restart(image)
    filter_programs(emu, shell, files, check, size)
    check("more, wc and hexdump")
    monitor_programs(emu, shell, files, check, size)

    # A full disk: the file ends where the last block does
    image = RamDisk(size)
    files.clear()
    files["fill"] = bytes(range(251)) * ((total - 5) * 256 // 251) + b"end"
    image.add("fill", files["fill"])
    left = total - blocks()
    shell = restart(image)
    check("start with an almost full disk")
    shell.fails("copy f3000 b:full")
    files["full"] = content(3000)[:left * 256]
    check("a full disk")
    shell.run("cat f1 > b:none")
    files["none"] = b""
    check("writing to a full disk")
    editor = Editor(shell, "b:fill2")
    editor.type("text")
    editor.save("Not saved, the disk is full")
    editor.quit()
    check("edit with a full disk")
    shell.run("rm b:fill", "")
    del files["fill"]
    shell.run("copy f3000 b:again", "")
    files["again"] = content(3000)
    check("rm on a full disk")

    # A full directory
    image = RamDisk(size)
    files.clear()
    for n in range(95):
        image.add(f"n{n}", b"")
        files[f"n{n}"] = b""
    shell = restart(image)
    shell.run("copy f64 b:last", "")
    files["last"] = content(64)
    shell.fails("copy f64 b:more")
    check("a full directory")

    # Damage: lists that are too short, end in a loop, or share a block; a lost
    # block; no header
    image = RamDisk(size)
    files.clear()
    data = content(1000)
    chains = {name: image.add(name, data) for name in ("ok", "short", "loop", "alien", "shared")}
    image.link(chains["short"][1], None)
    image.link(chains["loop"][2], chains["loop"][0])
    image.link(chains["alien"][0], total)
    image.link(chains["shared"][0], chains["ok"][1])
    lost = image.add("lost", data, DS_NEW)
    image.link(lost[0], lost[0])
    shell = restart(image)
    files.update({"ok": data, "short": data[:512], "loop": data[:768], "alien": data[:256],
                  "shared": data[:256]})
    check("start with a damaged drive")
    image.data[3] ^= 1
    restart(image)
    files.clear()
    check("start without a header")
    return f"{total} blocks, edit has space for {capacity} characters"


# ROMs that are used with the shell
SHELLS = {"geckos": run_geckos, "disk": run_disk}

# ROMs that need input while they run
DRIVERS = {"keyboard": drive_keyboard, "kkbd": drive_kkbd}


def ram_size(rom):
    """PRG RAM size that the NES 2.0 header asks for."""
    with open(rom, "rb") as f:
        code = f.read(16)[10]
    return 64 << (code & 0x0F or code >> 4)


def ram_type(rom):
    """The name that the emulator has for the PRG RAM."""
    with open(rom, "rb") as f:
        return "nesSaveRam" if f.read(16)[6] & 2 else "nesWorkRam"


def read_label(emu, name, length=1):
    label = emu.call("get_label_address", label=name)
    data = emu.call("read_memory", address=label["address"], length=length,
                    type=label["memoryType"], format="bytes")
    return data["bytes"]


def stack_use(emu, rom):
    """Free bytes of the stacks after a kernel test, see ktests/ktestlib.i65."""
    with open(os.path.splitext(rom)[0] + ".mlb") as f:
        if ":stackinfo\n" not in f.read():
            return ""
    fill, size = read_label(emu, "stackinfo", 2)
    if (fill, size) != (STACKFILL, STACKSIZE):
        raise TestFailure("the stack sizes of the test do not match")
    return free_stacks(emu)

CON_TOP, CON_ROWS, CON_COLS = 1, 28, 32     # config.i65


def console(emu, frames=60):
    """The rows of the console as text and as a list of reverse columns."""
    if frames:
        emu.call("advance_frame", frames=frames)    # until everything is printed
    tiles = emu.call("read_memory", address=0, length=30 * CON_COLS, type="nesNametableRam",
                     format="bytes")["bytes"]
    rows = [tiles[n:n + CON_COLS] for n in range(0, len(tiles), CON_COLS)]
    for n in (*range(CON_TOP), *range(CON_TOP + CON_ROWS, 30)):
        if set(rows[n]) != {0x20}:
            raise TestFailure(f"something is printed outside of the console, in row {n}")
    rows = rows[CON_TOP:CON_TOP + CON_ROWS]
    return (["".join(chr(tile & 0x7F) for tile in row).rstrip() for row in rows],
            [{x for x, tile in enumerate(row) if tile & 0x80} for row in rows])


def compare(what, seen, expected):
    for n, (a, b) in enumerate(zip(seen, expected)):
        if a != b:
            raise TestFailure(f"{what} of row {n} is {a!r}, expected {b!r}")


def check_kcon(emu):
    """The screen that ktests/kcon.a65 has to print."""
    rows, reverse = console(emu)
    chars = "".join(map(chr, range(0x20, 0x7F)))
    expected = {
        0: "      GeckOS for the NES", 2: "Multitasking on a 6502 with",
        3: "2 KB of RAM and a cartridge.", 5: chars[:32], 6: chars[32:64], 7: chars[64:],
        9: "backspace", 10: "delete", 11: "insert", 12: "clear",
        14: "    two", 15: "    three", 18: " Ready", 27: "L" + 29 * " " + "R"}
    compare("text", rows, [expected.get(n, "") for n in range(CON_ROWS)])

    reverse[18].discard(8)      # the cursor blinks there
    expected = {0: set(range(32)), 18: set(range(7))}
    compare("reverse part", reverse, [expected.get(n, set()) for n in range(CON_ROWS)])


def check_kscroll(emu):
    """The last lines of the three tasks of ktests/kscroll.a65, in any order."""
    rows, _ = console(emu)
    if rows[-1] != "All tasks are done.":
        raise TestFailure(f"the last row is {rows[-1]!r}")
    count = {"A": 20, "B": 20, "C": 20}
    for n, row in reversed(list(enumerate(rows[:-1]))):
        task = row[5:6]
        if task in count:
            count[task] -= 1
        if task not in count or row != f"Task {task} prints line {count[task]:02}":
            raise TestFailure(f"row {n} is {row!r}, does not fit to the rows below")


# ROMs that leave something on the console
SCREENS = {"kcon": check_kcon, "kscroll": check_kscroll}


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
    result_rom = rom
    if name in SHELLS:
        # Under another name, as the emulator saves the RAM in a file with that name.
        # Without this file, the test starts with an empty drive b:
        rom = os.path.join(os.path.dirname(rom), "results", f"test-{name}.nes")
        shutil.copy(result_rom, rom)
        remove_saves()
    emu.call("load_rom", path=winpath(rom), paused=True)
    emu.call("load_labels", path=winpath(os.path.splitext(result_rom)[0] + ".mlb"), replace=True)

    # The emulator has to provide exactly the RAM that was configured, or the
    # result of the RAM test would not mean anything.
    sizes = {t["name"]: t["sizeBytes"] for t in emu.call("list_memory_types")["memoryTypes"]}
    if sizes.get(ram_type(rom), 0) != ram_size(rom):
        raise TestFailure(f"emulator has {sizes.get(ram_type(rom), 0)} bytes of PRG RAM, "
                          f"the header asks for {ram_size(rom)}")

    if name in SHELLS:          # not a test ROM, it has no status block
        try:
            detail = SHELLS[name](emu, rom)
        except (TestFailure, DiskError) as e:
            raise TestFailure(f"{e}, screen: {screenshot(emu, result_rom)}") from None
        return f"{detail}, screen: {screenshot(emu, result_rom)}"

    detail = DRIVERS[name](emu) if name in DRIVERS else None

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
                          f"X=${outcome['cpu']['X']:02X}, "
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
    detail = detail or f"{outcome['framesAdvanced']} frames"
    if name in SCREENS:
        try:
            SCREENS[name](emu)
        except TestFailure as e:
            raise TestFailure(f"{e}, screen: {screenshot(emu, rom)}") from None
        detail += f", screen: {screenshot(emu, rom)}"
    return detail + stack_use(emu, rom)


def remove_saves():
    for path in glob.glob(os.path.join(SAVES, "test-*")):
        os.remove(path)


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
    remove_saves()
    print(f"{len(args.roms) - failed} of {len(args.roms)} tests ok")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
