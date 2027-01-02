# NES port. See doc/nes.p.adoc.
#
#   make                  build geckos.nes, the system with a shell, and the test
#                         ROMs. Those in ktests run the kernel
#   make run              open geckos.nes in the emulator, to use it
#   make test             build and run the tests in the emulator
#   make test-all         run them for several PRG RAM sizes and options
#   make show-features    print what geckos.nes contains with these options
#
#   MAPPER=fme7           cartridge mapper, one of mapper/*.i65
#   PRGRAM=512            cartridge RAM in KB
#   TESTS="boot ram"      tests to build and run
#
# What is in geckos.nes, each is a list of features, groups and programs:
#
#   WITHOUT="edit lmon"   leave these out
#   WITH="edit"           add these, also if they are left out for this RAM size
#   FEATURES="ls cat"     only these, instead of what is chosen for the RAM size
#   DISKRAM=64            limit drive b: to this many KB
#   VARIANT=small         use build/<mapper>-<ram>-small, to keep several builds

MAPPER ?= fme7
PRGRAM ?= 512
COMMA = ,
FSROM_BANKS = $(shell echo $$(( $(GECKOS_PRGROM) / 8 - 4 )))
TESTS ?= $(filter-out $(EXTRATESTS),$(ALLTESTS))

HWTESTS = $(sort $(patsubst tests/%.a65,%,$(wildcard tests/*.a65)))
KTESTS = $(sort $(patsubst ktests/%.a65,%,$(wildcard ktests/*.a65)))
# these have lib6502 in the ROM
LIBTESTS = klib
NOLIBTESTS = $(filter-out $(LIBTESTS),$(KTESTS))
ALLTESTS = $(HWTESTS) $(KTESTS) geckos disk
# Features of geckos.nes. The order of the programs is that of the directory of a:.
PROGRAMS = ls cat ps lsh color rm mv cp edit kill more wc hexdump lsmem lmon
ITEMS = disk shell2 $(PROGRAMS)
GROUP_none =
GROUP_all = $(ITEMS)
GROUP_files = rm mv cp
GROUP_filters = more wc hexdump
GROUP_tasks = ps kill
GROUP_monitor = lsmem lmon
GROUPS = all none files filters tasks monitor

expand = $(foreach item,$(1),$(if $(filter $(item),$(GROUPS)),$(GROUP_$(item)),$(item)))

UNKNOWN = $(filter-out $(ITEMS) $(GROUPS),$(FEATURES) $(WITH) $(WITHOUT))
ifneq ($(strip $(UNKNOWN)),)
$(error unknown feature: $(strip $(UNKNOWN)); available: $(ITEMS), and the groups: $(GROUPS))
endif

ifdef FEATURES
CHOSEN := $(call expand,$(FEATURES))
else
CHOSEN := $(filter-out $(call expand,$(WITHOUT)),$(ITEMS))
# Less than 64K are only enough for the tasks, not for drive b:
ifneq ($(filter 8 16 32,$(PRGRAM)),)
CHOSEN := $(filter-out disk,$(CHOSEN))
endif
# These need a drive that can be written
ifeq ($(filter disk,$(CHOSEN)),)
CHOSEN := $(filter-out rm mv cp edit,$(CHOSEN))
endif
# These do not fit into the RAM that is left for a program. With 32K and one shell, a
# program gets a bank without the screens in it.
ifneq ($(filter 8 16,$(PRGRAM)),)
CHOSEN := $(filter-out lsh lmon,$(CHOSEN))
endif
ifneq ($(filter shell2,$(CHOSEN)),)
ifeq ($(PRGRAM),32)
CHOSEN := $(filter-out lsh lmon,$(CHOSEN))
endif
endif
endif
HAVE := $(filter $(filter-out $(call expand,$(WITHOUT)),$(CHOSEN)) $(call expand,$(WITH)),$(ITEMS))

DISKRAM ?= 512
ifneq ($(filter disk,$(HAVE)),)
ifneq ($(filter 8 16 32,$(PRGRAM)),)
$(error drive b: needs PRGRAM=64 or more)
endif
ifneq ($(shell test $(DISKRAM) -ge 16 && test $$(( $(DISKRAM) % 8 )) = 0 && echo ok),ok)
$(error DISKRAM=$(DISKRAM) has to be a multiple of 8, and 16 or more. WITHOUT=disk leaves drive b: out)
endif
OPTIONS = -DDISKRAM=$(DISKRAM)
else
OPTIONS = -DDISKRAM=0
endif
ifneq ($(filter shell2,$(HAVE)),)
OPTIONS += -DSHELL2
endif

# 64K have 32K for files, which is enough without the three large programs
GECKOS_PRGROM ?= $(if $(filter lsh edit lmon,$(HAVE)),128,64)

# The test of drive b: uses everything
ifneq ($(filter-out $(HAVE),$(ITEMS))$(filter-out 512,$(DISKRAM)),)
EXTRATESTS = disk
endif

MAPPERS = $(patsubst mapper/%.i65,%,$(wildcard mapper/*.i65))

ifeq ($(filter $(MAPPER),$(MAPPERS)),)
$(error MAPPER=$(MAPPER) is not supported, use one of: $(MAPPERS))
endif
include mapper/$(MAPPER).mk
ifeq ($(filter $(PRGRAM),$(MAPPER_PRGRAM)),)
$(error PRGRAM=$(PRGRAM) is not supported by $(MAPPER), use one of: $(MAPPER_PRGRAM))
endif
ifneq ($(filter-out $(ALLTESTS),$(TESTS)),)
$(error unknown test: $(filter-out $(ALLTESTS),$(TESTS)); available: $(ALLTESTS))
endif
ifneq ($(filter $(EXTRATESTS),$(TESTS)),)
$(error the test $(EXTRATESTS) needs all features: PRGRAM=64 or more, and none of the options for them)
endif

export PATH := $(abspath ../../.tools/xa65/bin):$(PATH)

XA = xa -k -XMASM -Iinclude -I. -Itests -Iktests -I../../include -I../.. -DPRGRAM=$(PRGRAM) -DMAPPER_FILE=\"mapper/$(MAPPER).i65\" $(OPTIONS)

# RAMSTART in config.i65: the RAM for programs in the bank of a task
RAMSTART = 25216

BUILD = build/$(MAPPER)-$(PRGRAM)$(VARIANT:%=-%)
ROMS = $(TESTS:%=$(BUILD)/%.nes)
# options has what was chosen for the last build, and is only changed if that changes
SOURCES = $(BUILD)/options $(wildcard *.a65 *.i65 mapper/*.i65 tests/*.i65 tests/lib/*.a65)
KSOURCES = $(SOURCES) $(wildcard include/*.i65 kernel/*.a65 devices/*.a65 ktests/*.i65 ../../kernel/*.a65 ../../devices/*.a65 ../../include/*.i65 ../../sysapps/mon/*.a65 ../../lib6502/*.a65)

all: $(BUILD)/geckos.nes $(ROMS)

$(BUILD):
	mkdir -p $@

$(BUILD)/options: FORCE | $(BUILD)
	@echo "$(HAVE)" > $@.new
	@echo "DISKRAM=$(DISKRAM) PRGROM=$(GECKOS_PRGROM)" >> $@.new
	@if cmp -s $@.new $@; then rm $@.new; else mv $@.new $@; fi

$(BUILD)/header.bin: header.a65 $(SOURCES) Makefile | $(BUILD)
	$(XA) -o $@ $<

$(BUILD)/geckos-header.bin: header.a65 $(SOURCES) Makefile | $(BUILD)
	$(XA) -DPRGROM=$(GECKOS_PRGROM) -DBATTERY -o $@ $<

$(BUILD)/disk-header.bin: header.a65 $(SOURCES) Makefile | $(BUILD)
	$(XA) -DPRGROM=$(DISK_PRGROM) -DBATTERY -o $@ $<

$(BUILD)/font.chr: font.a65 tools/mkchr.py Makefile | $(BUILD)
	$(XA) -o $(BUILD)/font.bin $<
	python3 tools/mkchr.py $(BUILD)/font.bin $@

# PRG ROM banks 0-2 are switchable, bank 3 is the fixed one with the test
$(BUILD)/banks.bin $(BUILD)/banks.lab &: tests/lib/banks.a65 $(SOURCES) Makefile | $(BUILD)
	$(XA) -R -bt 32768 -bz 16 -bb 1792 -o $(BUILD)/banks.o65 -l $(BUILD)/banks.lab $<
	reloc65 -xt -o $(BUILD)/banks.bin $(BUILD)/banks.o65

$(HWTESTS:%=$(BUILD)/%.bin): $(BUILD)/%.bin: tests/%.a65 $(SOURCES) Makefile | $(BUILD)
	$(XA) -R -bt 57344 -bz 16 -bb 1792 -o $(BUILD)/$*.o65 -l $(BUILD)/$*.lab $<
	reloc65 -xt -o $(BUILD)/$*.bin $(BUILD)/$*.o65

# Kernel in the fixed bank, test programs in the others. The segment addresses
# are explained in kernrom.a65.
$(BUILD)/kernrom.bin: kernrom.a65 $(KSOURCES) Makefile | $(BUILD)
	$(XA) -R -bt 57344 -bz 8 -bd 768 -bb 1216 -o $(BUILD)/kernrom.o65 -l $(BUILD)/kernrom.lab $<
	reloc65 -xt -o $@ $(BUILD)/kernrom.o65

# lib6502 is in the third bank, its data at the start of the RAM for programs
$(BUILD)/librom.bin: librom.a65 $(KSOURCES) Makefile | $(BUILD)
	$(XA) -R -bt 49152 -bz 104 -bd $(RAMSTART) -o $(BUILD)/librom.o65 -l $(BUILD)/librom.lab $<
	reloc65 -xt -o $@ $(BUILD)/librom.o65

# Programs and files for the ROM file system
$(BUILD)/romfs: | $(BUILD)
	mkdir -p $@

$(BUILD)/romfs/ls: ../../apps/file/ls.a65 ../../apps/common.a65 | $(BUILD)/romfs
	(cd ../../apps/file && xa -k -XMASM -I../../arch/nes/include -I../../include -I../.. -R -LLIB6502 ls.a65 -o $(abspath $@))

$(BUILD)/romfs/rm $(BUILD)/romfs/mv: $(BUILD)/romfs/%: ../../apps/file/%.a65 ../../apps/common.a65 | $(BUILD)/romfs
	(cd ../../apps/file && xa -k -XMASM -I../../arch/nes/include -I../../include -I../.. -R -LLIB6502 $*.a65 -o $(abspath $@))

$(BUILD)/romfs/cp: ../../apps/file/cp.a65 ../../apps/common.a65 | $(BUILD)/romfs
	(cd ../../apps/file && xa -k -XMASM -I../../arch/nes/include -I../../include -I../.. -R -LLIB6502 -LOSA2KERNEL cp.a65 -o $(abspath $@))

FILTERS = $(BUILD)/romfs/cat $(BUILD)/romfs/more $(BUILD)/romfs/wc $(BUILD)/romfs/hexdump

$(FILTERS): $(BUILD)/romfs/%: ../../apps/filter/%.a65 ../../apps/filter/loop.a65 ../../apps/common.a65 include/lib6502.i65 | $(BUILD)/romfs
	(cd ../../apps/filter && xa -k -XMASM -I../../arch/nes/include -I../../include -I../.. -R -LLIB6502 $*.a65 -o $(abspath $@))

$(BUILD)/romfs/ps $(BUILD)/romfs/kill: $(BUILD)/romfs/%: ../../sysapps/%.a65 ../../apps/common.a65 | $(BUILD)/romfs
	(cd ../../sysapps && xa -XCA65 -I../arch/nes/include -I../include -I.. -R -LLIB6502 -LOSA2KERNEL $*.a65 -o $(abspath $@))

$(BUILD)/romfs/lsmem: ../../sysapps/lsmem.a65 ../../apps/common.a65 include/lib6502.i65 | $(BUILD)/romfs
	(cd ../../sysapps && xa -XCA65 -I../arch/nes/include -I../include -I.. -R -LLIB6502 -LOSA2KERNEL lsmem.a65 -o $(abspath $@))

# without -XMASM: in shmon.a65, there is code behind a colon in comments
$(BUILD)/romfs/lmon: ../../apps/lmon/lmon.a65 ../../apps/lmon/shmon.a65 include/lib6502.i65 | $(BUILD)/romfs
	(cd ../../apps/lmon && xa -I../../arch/nes/include -I../../include -I../.. -R -LLIB6502 -LOSA2KERNEL lmon.a65 -o $(abspath $@))

$(BUILD)/romfs/lsh: ../../apps/lsh/lsh.a65 | $(BUILD)/romfs
	(cd ../../apps/lsh && xa -XCA65 -I../../arch/nes/include -I../../include -I../.. -R -LOSA2KERNEL -LLIB6502 lsh.a65 -o $(abspath $@))

$(BUILD)/romfs/color $(BUILD)/romfs/edit: $(BUILD)/romfs/%: romfs/%.a65 ../../apps/common.a65 ../../include/tcdefs.i65 | $(BUILD)/romfs
	xa -k -XMASM -Iinclude -I../../include -I../.. -R -LLIB6502 $< -o $@

ROMFS_FILES = romfs/readme $(patsubst %,$(BUILD)/romfs/%,$(filter $(HAVE),$(PROGRAMS)))

$(BUILD)/fsrom.bin: $(ROMFS_FILES) tools/mkfsrom.py Makefile $(BUILD)/options | $(BUILD)
	python3 tools/mkfsrom.py -o $@ --bank 3 --banks $(FSROM_BANKS) $(ROMFS_FILES)

# disk.nes is geckos.nes with more files, to test drive b:. They need a larger ROM
DISK_PRGROM = 128
TESTSIZES = 0 1 63 64 255 256 257 512 2000 3000 8193
TESTFILES = $(TESTSIZES:%=$(BUILD)/testfs/f%)

$(TESTFILES) &: tools/mktestfiles.py Makefile | $(BUILD)
	mkdir -p $(BUILD)/testfs
	python3 tools/mktestfiles.py $(BUILD)/testfs $(TESTSIZES)

TESTPROGS = $(BUILD)/testfs/over $(BUILD)/testfs/hold

$(TESTPROGS): $(BUILD)/testfs/%: tests/disk/%.a65 $(TESTFILES)
	xa -k -XMASM -Iinclude -I../../include -I../.. -R -LLIB6502 -LOSA2KERNEL $< -o $@

$(BUILD)/disk-fsrom.bin: $(ROMFS_FILES) $(TESTFILES) $(TESTPROGS) tools/mkfsrom.py Makefile | $(BUILD)
	python3 tools/mkfsrom.py -o $@ --bank 3 --banks $$(( $(DISK_PRGROM) / 8 - 4 )) $(ROMFS_FILES) $(TESTFILES) $(TESTPROGS)

$(KTESTS:%=$(BUILD)/%.bin): $(BUILD)/%.bin: ktests/%.a65 $(KSOURCES) Makefile | $(BUILD)
	$(XA) -R -bt 32768 -bz 64 -bd 1920 -bb $(RAMSTART) -o $(BUILD)/$*.o65 -l $(BUILD)/$*.lab $<
	reloc65 -xt -o $@ $(BUILD)/$*.o65

# The data of the shells and fsrom is behind the library data in their RAM banks
$(BUILD)/geckos.bin: geckos.a65 $(KSOURCES) Makefile | $(BUILD)
	$(XA) -R -bt 32768 -bz 64 -bd 25344 -o $(BUILD)/geckos.o65 -l $(BUILD)/geckos.lab $<
	reloc65 -xt -o $@ $(BUILD)/geckos.o65

define check_size
@test "$$(stat -c %s $@)" = 40976 || { echo "$@: wrong size"; rm -f $@; exit 1; }
endef

$(HWTESTS:%=$(BUILD)/%.nes): $(BUILD)/%.nes: $(BUILD)/header.bin $(BUILD)/banks.bin $(BUILD)/%.bin $(BUILD)/font.chr tools/lab2mlb.py
	python3 tools/lab2mlb.py -o $(BUILD)/$*.mlb 0:$(BUILD)/banks.lab 3:$(BUILD)/$*.lab
	cat $(BUILD)/header.bin $(BUILD)/banks.bin $(BUILD)/$*.bin $(BUILD)/font.chr > $@
	$(check_size)

$(BUILD)/geckos.nes: $(BUILD)/geckos-header.bin $(BUILD)/geckos.bin $(BUILD)/librom.bin $(BUILD)/fsrom.bin $(BUILD)/kernrom.bin $(BUILD)/font.chr tools/lab2mlb.py
	python3 tools/lab2mlb.py --header $< -o $(BUILD)/geckos.mlb 0-2:$(BUILD)/geckos.lab 2:$(BUILD)/librom.lab $$(( $(GECKOS_PRGROM) / 8 - 1 )):$(BUILD)/kernrom.lab
	cat $(BUILD)/geckos-header.bin $(BUILD)/geckos.bin $(BUILD)/librom.bin $(BUILD)/fsrom.bin $(BUILD)/kernrom.bin $(BUILD)/font.chr > $@
	@test "$$(stat -c %s $@)" = "$$(( 16 + $(GECKOS_PRGROM) * 1024 + 8192 ))" || { echo "$@: wrong size"; rm -f $@; exit 1; }

# The test loads boot.nes in between, so that the emulator saves and reloads the RAM
$(BUILD)/disk.nes: $(BUILD)/geckos.nes $(BUILD)/disk-header.bin $(BUILD)/disk-fsrom.bin | $(BUILD)/boot.nes
	python3 tools/lab2mlb.py --header $(BUILD)/disk-header.bin -o $(BUILD)/disk.mlb 0-2:$(BUILD)/geckos.lab 2:$(BUILD)/librom.lab $$(( $(DISK_PRGROM) / 8 - 1 )):$(BUILD)/kernrom.lab
	cat $(BUILD)/disk-header.bin $(BUILD)/geckos.bin $(BUILD)/librom.bin $(BUILD)/disk-fsrom.bin $(BUILD)/kernrom.bin $(BUILD)/font.chr > $@

$(LIBTESTS:%=$(BUILD)/%.nes): $(BUILD)/%.nes: $(BUILD)/header.bin $(BUILD)/%.bin $(BUILD)/librom.bin $(BUILD)/kernrom.bin $(BUILD)/font.chr tools/lab2mlb.py
	python3 tools/lab2mlb.py -o $(BUILD)/$*.mlb 0-2:$(BUILD)/$*.lab 2:$(BUILD)/librom.lab 3:$(BUILD)/kernrom.lab
	cat $(BUILD)/header.bin $(BUILD)/$*.bin $(BUILD)/librom.bin $(BUILD)/kernrom.bin $(BUILD)/font.chr > $@
	$(check_size)

$(NOLIBTESTS:%=$(BUILD)/%.nes): $(BUILD)/%.nes: $(BUILD)/header.bin $(BUILD)/%.bin $(BUILD)/kernrom.bin $(BUILD)/font.chr tools/lab2mlb.py
	python3 tools/lab2mlb.py -o $(BUILD)/$*.mlb 0-2:$(BUILD)/$*.lab 3:$(BUILD)/kernrom.lab
	cat $(BUILD)/header.bin $(BUILD)/$*.bin $(BUILD)/kernrom.bin $(BUILD)/font.chr > $@
	$(check_size)

test: all
	python3 tools/run_tests.py $(ROMS)

# The emulator names the file with the contents of drive b: after the ROM. So it
# gets a name of its own for each RAM and drive size, and no test changes that file.
RUNROM = $(BUILD)/geckos-$(MAPPER)-$(PRGRAM)$(if $(filter-out 512,$(DISKRAM)),-disk$(DISKRAM)).nes

$(RUNROM): $(BUILD)/geckos.nes
	cp $< $@

run: $(RUNROM)
	../../.tools/mesen2-mcp/Mesen.exe "$$(wslpath -w $<)"

test-all:
	set -e; for r in 8 16 32 64 128 512; do $(MAKE) test PRGRAM=$$r; done
	$(MAKE) test TESTS=geckos VARIANT=none PRGRAM=512 FEATURES=none
	$(MAKE) test TESTS=geckos VARIANT=nodisk PRGRAM=512 WITHOUT="disk monitor"
	$(MAKE) test TESTS=geckos VARIANT=smalldisk PRGRAM=512 DISKRAM=64 WITHOUT=edit
	$(MAKE) test TESTS=geckos VARIANT=oneshell PRGRAM=32 WITHOUT=shell2
	$(MAKE) test TESTS=geckos VARIANT=oneshell PRGRAM=8 WITHOUT=shell2

show-features:
	@echo "in geckos.nes: $(HAVE)"
	@echo "left out:      $(filter-out $(HAVE),$(ITEMS))"
	@echo "ROM $(GECKOS_PRGROM) KB, RAM $(PRGRAM) KB$(if $(filter-out 512,$(DISKRAM)),$(if $(filter disk,$(HAVE)),$(COMMA) drive b: limited to $(DISKRAM) KB))"

clean:
	rm -rf build

FORCE:

.PHONY: all run test test-all show-features clean FORCE
.SECONDARY:
.DELETE_ON_ERROR:
