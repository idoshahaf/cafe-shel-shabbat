"""Copy files to an ESP8266 running MicroPython.

mpremote opens the port with DTR/RTS asserted, which auto-resets ESP8266
boards; the boot output then makes it fail to enter raw REPL. Here we open
the port with DTR/RTS low and enter raw REPL without a soft reset (which
prints unparsable boot garbage on ESP8266), then use mpremote's transport.
usage: python pc/upload.py PORT file [file ...]
       python pc/upload.py --wifi HOST file [file ...]
"""
import argparse
import gzip
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import serial
from mpremote.transport_serial import SerialTransport

DEVICE_DIR = Path(__file__).resolve().parents[1] / "device"
PRECOMPILE = ("app.py", "ota.py", "indicator.py")


def prepare(path):
    # Avoid parsing the application or updater on the ESP8266's small heap.
    if path.name not in PRECOMPILE:
        return path.name, path.read_bytes()
    with TemporaryDirectory() as tmp:
        output = Path(tmp) / path.with_suffix(".mpy").name
        subprocess.run(
            [sys.executable, "-m", "mpy_cross", "-msmall-int-bits=31",
             "-s", path.name, "-o", str(output), str(path)],
            check=True,
        )
        return output.name, output.read_bytes()


def prepare_files(paths):
    sources = []
    for path in paths:
        name, data = prepare(path)
        sources.append((name, data))
        if name == "index.html":
            # Compress on the PC so the ESP can stream either version from flash.
            sources.append(("index.html.gz", gzip.compress(data, mtime=0)))
    return sources


def upload_usb(port, sources):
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
    for name, data in sources:
        if name.endswith(".mpy"):
            temp = name + ".tmp"
            t.fs_writefile(temp, data)
            if t.fs_readfile(temp) != data:
                sys.exit(f"Failed to verify {name} on the board")
            t.exec(f"import os\nos.rename({temp!r}, {name!r})")
            # A leftover source file would shadow the precompiled module.
            source = name[:-4] + ".py"
            if t.fs_exists(source):
                t.fs_rmfile(source)
        else:
            t.fs_writefile(name, data)
        print("copied", name)
    t.exit_raw_repl()
    t.serial.write(b"\x04")  # soft reset so boot.py/main.py run
    t.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wifi", action="store_true", help="use authenticated HTTP instead of USB")
    parser.add_argument("target", help="serial port or Wi-Fi hostname")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()
    paths = []
    for filename in args.files:
        # Keep supporting FILES=app.py and explicit paths such as device/app.py.
        path = Path(filename)
        if not path.is_file():
            path = DEVICE_DIR / filename
        if not path.is_file():
            sys.exit("Missing upload file: " + filename)
        paths.append(path)

    sources = prepare_files(paths)
    if args.wifi:
        from upload_wifi import upload
        upload(args.target, sources, DEVICE_DIR.parent / "upload.key")
    else:
        upload_usb(args.target, sources)


if __name__ == "__main__":
    main()
