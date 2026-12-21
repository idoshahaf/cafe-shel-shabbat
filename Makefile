# ESP8266 MicroPython helper
# Override on the command line, e.g.:  make flash PORT=/dev/cu.usbserial-0001

PORT     ?= $(firstword $(wildcard /dev/cu.usbserial-* /dev/cu.SLAB_USBtoUART /dev/ttyUSB*))
HOST     ?= cafe-shel-shabbat.local
BAUD     ?= 460800
MPY_PYTHON ?= .venv/bin/python
WEB_FILES := index.html manifest.webmanifest sw.js icon-192.png icon-512.png maskable.png apple-touch-icon.png
FILES ?= wifi-secrets.txt upload.key days.py settings.py indicator.py wifi.py mdns.py captive.py http_io.py brew.py ota.py boot.py app.py main.py $(WEB_FILES)
FIRMWARE ?= $(lastword $(sort $(wildcard firmware/*.bin)))

.PHONY: flash upload upload-wifi repl secrets publish-pages

# Erase the whole flash, then write the firmware at offset 0 (ESP8266)
flash:
	@test -n "$(PORT)" || { echo "No serial port found, set PORT=..."; exit 1; }
	@test -n "$(FIRMWARE)" || { echo "No .bin in firmware/"; exit 1; }
	"$(MPY_PYTHON)" -m esptool --port "$(PORT)" erase-flash
	"$(MPY_PYTHON)" -m esptool --port "$(PORT)" --baud $(BAUD) write-flash --flash-mode dio 0 $(FIRMWARE)

# Copy the app files (FILES) to the device, then reset it.
# Uses pc/upload.py instead of `mpremote fs cp`, which fails to enter raw REPL on
# ESP8266 because opening the port resets the board.
upload: secrets
	@test -n "$(PORT)" || { echo "No serial port found, set PORT=..."; exit 1; }
	"$(MPY_PYTHON)" pc/upload.py "$(PORT)" $(FILES)

# The initial USB upload provisions upload.key. Never send secrets over HTTP.
upload-wifi:
	"$(MPY_PYTHON)" pc/upload.py --wifi "$(HOST)" $(filter-out wifi-secrets.txt upload.key,$(FILES))

repl:
	"$(MPY_PYTHON)" -m mpremote connect "$(PORT)" repl

# Edit wifi-secrets.txt at the repo root to set your own WPA2 passphrase.
secrets:
	@"$(MPY_PYTHON)" -B pc/generate_secrets.py

publish-pages:
	"$(MPY_PYTHON)" pc/pages.py
