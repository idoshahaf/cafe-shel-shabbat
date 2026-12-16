"""Copy files to an ESP8266 running MicroPython.

mpremote opens the port with DTR/RTS asserted, which auto-resets ESP8266
boards; the boot output then makes it fail to enter raw REPL. Here we open
the port with DTR/RTS low and enter raw REPL without a soft reset (which
prints unparsable boot garbage on ESP8266), then use mpremote's transport.
usage: python pc/upload.py PORT file [file ...]
"""
import sys
import time
from pathlib import Path

import serial
from mpremote.transport_serial import SerialTransport

DEVICE_DIR = Path(__file__).resolve().parents[1] / "device"

port, files = sys.argv[1], sys.argv[2:]
sources = []
for filename in files:
    # Keep supporting FILES=app.py and explicit paths such as device/app.py.
    path = Path(filename)
    if not path.is_file():
        path = DEVICE_DIR / filename
    if not path.is_file():
        sys.exit("Missing upload file: " + filename)
    sources.append(path)

t = SerialTransport.__new__(SerialTransport)
t.in_raw_repl = False
t.use_raw_paste = True
t.device_name = port
t.mounted = False
t.is_pty = False
t.serial = serial.Serial(baudrate=115200, timeout=None, interCharTimeout=1)
t.serial.port = port
t.serial.dtr = False
t.serial.rts = False
t.serial.open()

# The open-triggered reset runs boot.py, which can block ~15 s trying to join
# Wi-Fi. Wait until the app announces it is serving (or a timeout), then
# interrupt it with Ctrl-C and drain.
t.serial.timeout = 0.3
deadline = time.time() + 45
buf = b""
while time.time() < deadline and b"serving on port" not in buf and b">>> " not in buf:
    buf = (buf + t.serial.read(200))[-300:]
time.sleep(0.5)
t.serial.reset_input_buffer()
t.serial.write(b"\x03\x03")
time.sleep(0.5)
t.serial.timeout = None
t.serial.reset_input_buffer()
t.enter_raw_repl(soft_reset=False)
for path in sources:
    t.fs_writefile(path.name, path.read_bytes())
    print("copied", path.name)
t.exit_raw_repl()
t.serial.write(b"\x04")  # soft reset so boot.py/main.py run
t.close()
