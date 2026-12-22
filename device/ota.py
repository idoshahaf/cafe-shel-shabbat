"""Authenticated, streaming application updates for the ESP8266."""
import hashlib
import os
import struct
import time

FILES = ("days.py", "settings.py", "wifi.py", "mdns.py", "captive.py",
         "http_io.py", "brew.py", "ota.mpy", "boot.py", "app.mpy",
         "main.py", "index.html", "index.html.gz", "indicator.mpy", "manifest.webmanifest",
         "sw.js", "icon-192.png", "icon-512.png", "maskable.png", "apple-touch-icon.png")
_nonce = None
_issued = 0


def _mac(key, message):
    # MicroPython has SHA-256 but no hmac module. The key is always 32 bytes.
    pad = bytearray(64)
    pad[:32] = key
    for i in range(64):
        pad[i] ^= 0x36
    inner = hashlib.sha256(pad)
    inner.update(message)
    for i in range(64):
        pad[i] ^= 0x36 ^ 0x5c
    outer = hashlib.sha256(pad)
    outer.update(inner.digest())
    return outer.digest()


def _matches(a, b):
    diff = 0
    for i in range(32):
        diff |= a[i] ^ b[i]
    return diff == 0


class Reader:
    """Consume the body prefix already received with the HTTP headers first."""
    def __init__(self, sock, length, prefix):
        self.sock = sock
        self.remaining = length
        self.prefix = prefix

    def take(self, n):
        if n > self.remaining:
            raise ValueError
        data = self.prefix[:n]
        self.prefix = self.prefix[n:]
        while len(data) < n:
            if time.ticks_diff(time.ticks_ms(), _issued) >= 60000:
                raise ValueError
            block = self.sock.recv(n - len(data))
            if not block:
                raise ValueError
            data += block
        self.remaining -= n
        return data


def _stage(reader, expected):
    # Records: 1-byte name length, 4-byte big-endian size, name, contents.
    digest = hashlib.sha256()
    names = []
    while reader.remaining:
        header = reader.take(5)
        name_len, size = struct.unpack(">BI", header)
        raw = reader.take(name_len)
        name = raw.decode()
        if name not in FILES or name in names or not size or size > reader.remaining:
            raise ValueError
        names.append(name)
        digest.update(header)
        digest.update(raw)
        with open(name + ".new", "wb") as f:
            while size:
                block = reader.take(min(512, size))
                if f.write(block) != len(block):
                    raise OSError
                digest.update(block)
                size -= len(block)
    if not names or not _matches(digest.digest(), expected):
        raise ValueError
    # Only a complete authenticated batch can make it into the boot journal.
    journal = "\n".join(names)
    with open("update.tmp", "w") as f:
        if f.write(journal) != len(journal):
            raise OSError
    os.rename("update.tmp", "update.ready")


def handle(method, sock, body):
    global _nonce, _issued
    binary = "application/octet-stream"
    try:
        with open("upload.key", "rb") as f:
            key = f.read(33)
        if len(key) != 32:
            raise OSError
        if method == "GET":
            _nonce = os.urandom(16)
            _issued = time.ticks_ms()
            return "200 OK", binary, _nonce + _mac(key, b"hello" + _nonce), False
        nonce, _nonce = _nonce, None
        if nonce is None or not 0 <= time.ticks_diff(time.ticks_ms(), _issued) < 60000:
            return "403 Forbidden", "text/plain", "Request a fresh challenge", False
        length, prefix = body
        reader = Reader(sock, length, prefix)
        expected = reader.take(32)
        tag = reader.take(32)
        if not _matches(tag, _mac(key, b"put" + nonce + expected)):
            return "403 Forbidden", "text/plain", "Upload authentication failed", False
        receipt = _mac(key, b"ok" + nonce + expected)
        _stage(reader, expected)
        return "200 OK", binary, receipt, True
    except ValueError:
        return "400 Bad Request", "text/plain", "Invalid or incomplete upload", False
    except OSError:
        return "503 Unavailable", "text/plain", "Check USB key provisioning and free space", False
