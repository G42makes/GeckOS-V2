-- Family BASIC keyboard for run_tests.py, as the emulator has no tool that
-- presses its keys. It answers the accesses to $4016 and $4017 in place of the
-- keyboard of the emulator; the protocol is described in keyboard.a65.
--
-- The pressed keys are in the sprite memory, which GeckOS does not use: the
-- first byte of each sprite is one row, in the format of kbd_rows. This way
-- run_tests.py can change them with write_memory at any time.

local row, column, enabled = 0, 0, false

emu.addMemoryCallback(function(address, value)
	local new = (value >> 1) & 1
	enabled = value & 4 ~= 0
	if value & 1 ~= 0 then
		row = 0
	elseif column == 1 and new == 0 then
		row = (row + 1) % 10
	end
	column = new
end, emu.callbackType.write, 0x4016)

emu.addMemoryCallback(function(address, value)
	local lines = 0
	if enabled then
		local keys = 0
		if row < 9 then
			keys = emu.read(row * 4, emu.memType.nesSpriteRam)
		end
		if column == 0 then
			keys = keys >> 4
		end
		lines = ~keys & 0x0f
	end
	return (value & 0xe1) | (lines << 1)
end, emu.callbackType.read, 0x4017)
