# NES port. See doc/nes.p.adoc.
#
#   make                  build the test ROMs
#   make test             build and run them in the emulator
#   make test-all         run them for several PRG RAM sizes
#
#   MAPPER=fme7           cartridge mapper, one of mapper/*.i65
#   PRGRAM=512            cartridge RAM in KB
#   TESTS="boot ram"      tests to build and run

MAPPER ?= fme7
PRGRAM ?= 512
TESTS ?= $(filter-out $(EXTRATESTS),$(ALLTESTS))

ALLTESTS = $(sort $(patsubst tests/%.a65,%,$(wildcard tests/*.a65)))
# Needs an emulator with the set_keyboard tool, which the release that setup.sh
# installs does not have. Only run on request: make test TESTS=keyboard
EXTRATESTS = keyboard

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

export PATH := $(abspath ../../.tools/xa65/bin):$(PATH)

XA = xa -XMASM -I. -Itests -I../../include -DPRGRAM=$(PRGRAM) -DMAPPER_FILE=\"mapper/$(MAPPER).i65\"

BUILD = build/$(MAPPER)-$(PRGRAM)
ROMS = $(TESTS:%=$(BUILD)/%.nes)
SOURCES = $(wildcard *.a65 *.i65 mapper/*.i65 tests/*.i65 tests/lib/*.a65)

all: $(ROMS)

$(BUILD):
	mkdir -p $@

$(BUILD)/header.bin: header.a65 $(SOURCES) Makefile | $(BUILD)
	$(XA) -o $@ $<

$(BUILD)/font.chr: font.a65 Makefile | $(BUILD)
	$(XA) -o $@ $<

# PRG ROM banks 0-2 are switchable, bank 3 is the fixed one with the test
$(BUILD)/banks.bin $(BUILD)/banks.lab &: tests/lib/banks.a65 $(SOURCES) Makefile | $(BUILD)
	$(XA) -R -bt 32768 -bz 16 -bb 1792 -o $(BUILD)/banks.o65 -l $(BUILD)/banks.lab $<
	reloc65 -xt -o $(BUILD)/banks.bin $(BUILD)/banks.o65

$(BUILD)/%.bin $(BUILD)/%.lab &: tests/%.a65 $(SOURCES) Makefile | $(BUILD)
	$(XA) -R -bt 57344 -bz 16 -bb 1792 -o $(BUILD)/$*.o65 -l $(BUILD)/$*.lab $<
	reloc65 -xt -o $(BUILD)/$*.bin $(BUILD)/$*.o65

$(BUILD)/%.nes: $(BUILD)/header.bin $(BUILD)/banks.bin $(BUILD)/%.bin $(BUILD)/font.chr tools/lab2mlb.py
	python3 tools/lab2mlb.py -o $(BUILD)/$*.mlb 0:$(BUILD)/banks.lab 3:$(BUILD)/$*.lab
	cat $(BUILD)/header.bin $(BUILD)/banks.bin $(BUILD)/$*.bin $(BUILD)/font.chr > $@
	@test "$$(stat -c %s $@)" = 40976 || { echo "$@: wrong size"; rm -f $@; exit 1; }

test: all
	python3 tools/run_tests.py $(ROMS)

test-all:
	set -e; for r in 8 32 128 512; do $(MAKE) test PRGRAM=$$r; done

clean:
	rm -rf build

.PHONY: all test test-all clean
.SECONDARY:
.DELETE_ON_ERROR:
