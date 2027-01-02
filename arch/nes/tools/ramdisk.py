"""Reads, checks and makes the contents of drive b:, see arch/nes/fsram.a65."""

import struct

BANK = 8192
BLOCK = 256
MAXENVS = 5             # config.i65, with 64 KB of RAM and more
ENTRIES, ENTRY = 96, 32
SIGNATURE = b"GeckOS disk\0\x01"
DIR, NEXTL, NEXTH = 0x400, 0x1000, 0x1800
END, FREE = 0xFE, 0xFF
DS_FILE, DS_NEW = 1, 2


class DiskError(Exception):
    pass


class RamDisk:
    """The RAM banks of the drive, from the complete cartridge RAM or empty."""

    def __init__(self, ram_size, ram=None, limit=512):
        self.banks = min(ram_size // BANK - 1 - MAXENVS, limit // 8)     # limit is DISKRAM
        self.start = MAXENVS * BANK
        self.blocks = (self.banks - 1) * 32
        if ram is not None:
            self.data = bytearray(ram[self.start:self.start + self.banks * BANK])
            return
        self.data = bytearray(self.banks * BANK)
        self.data[:14] = SIGNATURE + bytes([self.banks])
        for block in range(2048):
            self.data[NEXTH + block] = FREE if block < self.blocks else END

    def next(self, block):
        return self.data[NEXTL + block], self.data[NEXTH + block]

    def entries(self):
        """Number, state, name, first block and length of the used entries."""
        for n in range(ENTRIES):
            entry = self.data[DIR + n * ENTRY:DIR + (n + 1) * ENTRY]
            if entry[0]:
                yield (n, entry[0], entry[8:24].split(b"\0")[0].decode("latin-1"),
                       (entry[1], entry[2]), int.from_bytes(entry[3:6], "little"))

    def check(self):
        """Checks everything, returns the contents of all files and the free blocks."""
        if self.data[:14] != SIGNATURE + bytes([self.banks]):
            raise DiskError(f"wrong header {bytes(self.data[:14])}")
        files, owner = {}, {}
        for number, state, name, link, length in self.entries():
            if state != DS_FILE:
                raise DiskError(f"{name!r} has the state {state}")
            if not name or name in files:
                raise DiskError(f"the name {name!r} is empty or used twice")
            content = bytearray()
            while link[1] != END:
                block = link[0] + 256 * link[1]
                if block >= self.blocks:
                    raise DiskError(f"{name!r} has the illegal block {block}")
                if block in owner:
                    raise DiskError(f"block {block} is in {owner[block]!r} and {name!r}")
                owner[block] = name
                start = BANK + block * BLOCK
                content += self.data[start:start + BLOCK]
                link = self.next(block)
            if len(content) != (length + BLOCK - 1) // BLOCK * BLOCK:
                raise DiskError(f"{name!r} has {length} bytes in {len(content) // BLOCK} blocks")
            files[name] = bytes(content[:length])
        free = 0
        for block in range(self.blocks):
            if block in owner:
                continue
            if self.next(block)[1] != FREE:
                raise DiskError(f"block {block} is lost")
            free += 1
        return files, free

    def add(self, name, content, state=DS_FILE):
        """Adds a file, returns its blocks."""
        free = [block for block in range(self.blocks) if self.next(block)[1] == FREE]
        blocks = free[:(len(content) + BLOCK - 1) // BLOCK]
        used = [n for n, *_ in self.entries()]
        number = next(n for n in range(ENTRIES) if n not in used)
        for n, block in enumerate(blocks):
            start = BANK + block * BLOCK
            part = content[n * BLOCK:(n + 1) * BLOCK]
            self.data[start:start + len(part)] = part
            self.link(block, blocks[n + 1] if n + 1 < len(blocks) else None)
        first = struct.pack("<H", blocks[0]) if blocks else bytes([0, END])
        entry = bytes([state]) + first + len(content).to_bytes(3, "little") + b"\0\0" + name.encode()
        start = DIR + number * ENTRY
        self.data[start:start + ENTRY] = entry.ljust(ENTRY, b"\0")
        return blocks

    def link(self, block, target):
        low, high = (0, END) if target is None else (target & 255, target >> 8)
        self.data[NEXTL + block], self.data[NEXTH + block] = low, high
