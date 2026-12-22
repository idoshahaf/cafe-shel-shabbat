"""Exercise the PC sender, HTTP parser, device receiver and boot journal together."""
import gzip
import io
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from device import http_io, ota
from pc import upload_wifi

BOOT = Path(__file__).resolve().parents[1] / "device" / "boot.py"


class Socket(io.BytesIO):
    def recv(self, n):
        return self.read(min(n, 113))


class UploadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.key = os.urandom(32)
        Path("upload.key").write_bytes(self.key)
        Path("index.html").write_bytes(b"old page")
        page = b"new page" * 3000
        self.files = [("main.py", b"import app"), ("index.html", page),
                      ("index.html.gz", gzip.compress(page))]
        self.now = 1000
        clock = Mock(ticks_ms=lambda: self.now, ticks_diff=lambda a, b: a - b)
        self.enterContext(patch.object(ota, "time", clock))
        self.enterContext(patch.object(ota, "_nonce", None))

    def receive(self, body, cut=0):
        headers = f"POST /update HTTP/1.0\r\nContent-Length: {len(body)}\r\n\r\n"
        sock = Socket(headers.encode() + body[:len(body)-cut])
        method, path, prefix, _, _, _ = http_io.read_request(sock)
        self.assertEqual(path, "/update")
        return ota.handle(method, sock, prefix)

    def prepare(self, files=None):
        challenge = ota.handle("GET", None, None)[2]
        with patch.object(upload_wifi, "request", side_effect=[challenge, b""]) as request:
            with self.assertRaisesRegex(ValueError, "did not confirm"):
                upload_wifi.send("board", files or self.files, self.key)
        return request.call_args.args[2]

    def test_send_install_and_resume(self):
        def request(host, path, body=None):
            if body is None:
                return ota.handle("GET", None, None)[2]
            status, _, response, reboot = self.receive(body)
            self.assertEqual(status, "200 OK")
            self.assertTrue(reboot)
            return response

        with patch.object(upload_wifi, "request", request):
            upload_wifi.send("board", self.files, self.key)
        self.assertEqual(Path("index.html").read_bytes(), b"old page")
        # Simulate a power cut after the first rename, before the second.
        os.rename("main.py.new", "main.py")
        machine = Mock()
        machine.reset.side_effect = SystemExit
        with patch.dict(sys.modules, machine=machine), self.assertRaises(SystemExit):
            runpy.run_path(str(BOOT))
        for name, data in self.files:
            self.assertEqual(Path(name).read_bytes(), data)
        self.assertFalse(Path("update.ready").exists())
        self.assertEqual(Path("upload.key").read_bytes(), self.key)

    def test_failed_batch_never_activates(self):
        body = self.prepare()
        self.assertEqual(self.receive(body, cut=1)[0], "400 Bad Request")
        self.assertEqual(self.receive(body)[0], "403 Forbidden")
        body = self.prepare()
        self.assertEqual(self.receive(body[:-1] + b"!")[0], "400 Bad Request")
        for name in ("../main.py", "unauthorized.py"):
            self.assertEqual(self.receive(self.prepare([(name, b"x")]))[0], "400 Bad Request")
        self.assertFalse(Path("update.ready").exists())
        self.assertEqual(Path("index.html").read_bytes(), b"old page")

    def test_authentication_and_expiry(self):
        challenge = ota.handle("GET", None, None)[2]
        with patch.object(upload_wifi, "request", return_value=challenge) as request:
            with self.assertRaisesRegex(ValueError, "did not authenticate"):
                upload_wifi.send("board", self.files, os.urandom(32))
            request.assert_called_once()
        body = self.prepare()
        altered = body[:32] + bytes([body[32] ^ 1]) + body[33:]
        self.assertEqual(self.receive(altered)[0], "403 Forbidden")
        body = self.prepare()
        self.now += 60000
        self.assertEqual(self.receive(body)[0], "403 Forbidden")
        self.assertFalse(Path("main.py.new").exists())

    def test_secrets_are_never_bundled(self):
        for name in ("upload.key", "wifi-secrets.txt", "config.json"):
            with self.assertRaises(ValueError):
                upload_wifi.bundle([(name, b"private")])
