# ESP8266 MicroPython helper
# Override on the command line, e.g.:  make flash PORT=/dev/cu.usbserial-0001

PORT     ?= $(firstword $(wildcard /dev/cu.usbserial-* /dev/cu.SLAB_USBtoUART))
BAUD     ?= 460800
# python that has mpremote's package installed (taken from the mpremote shebang)
MPY_PYTHON ?= $(shell head -1 `which mpremote` | cut -c3-)
FILES ?= settings.py mdns.py boot.py app.py main.py index.html
FIRMWARE ?= $(lastword $(sort $(wildcard firmware/*.bin)))

.PHONY: flash upload repl

# Erase the whole flash, then write the firmware at offset 0 (ESP8266)
flash:
	@test -n "$(PORT)" || { echo "No serial port found, set PORT=..."; exit 1; }
	@test -n "$(FIRMWARE)" || { echo "No .bin in firmware/"; exit 1; }
	esptool --port $(PORT) erase-flash
	esptool --port $(PORT) --baud $(BAUD) write-flash --flash-mode dio 0 $(FIRMWARE)

# Copy the app files (FILES) to the device, then reset it.
# Uses upload.py instead of `mpremote fs cp`, which fails to enter raw REPL on
# ESP8266 because opening the port resets the board.
upload:
	$(MPY_PYTHON) upload.py $(PORT) $(FILES)

repl:
	mpremote connect $(PORT) repl
