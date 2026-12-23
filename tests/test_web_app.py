"""Check install metadata, asset delivery and available OTA space."""
import gzip
import json
import io
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from device import days, http_io, ota
from pc.upload import prepare_files
from pc.upload_wifi import bundle
from pc.pages import build

ROOT = Path(__file__).resolve().parents[1]
DEVICE = ROOT / "device"


class WebAppTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(sys.modules, machine=Mock(), settings=Mock(),
                                     wifi=Mock(), indicator=Mock(), brew=Mock(),
                                     http_io=http_io, days=days))
        from device import app
        self.app = app
        self.app.wifi.ap_has_client.return_value = False

    def test_assets_are_public_but_private_files_are_not(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(DEVICE)
        for name, mime in http_io.ASSETS.items():
            with self.subTest(name=name):
                status, ctype, payload, reboot = self.app.handle("GET", "/" + name, b"", "local")
                self.assertEqual((status, ctype, payload, reboot), ("200 OK", mime, name, False))
                client = Mock()
                http_io.respond(client, status, ctype, payload)
                sent = [call.args[0] for call in client.sendall.call_args_list]
                headers = "".join(part for part in sent if isinstance(part, str))
                chunks = [part for part in sent if isinstance(part, bytes)]
                self.assertIn("Content-Type: " + mime, headers)
                self.assertIn("Content-Length: %d" % Path(name).stat().st_size, headers)
                self.assertLessEqual(max(map(len, chunks)), 512)
                self.assertEqual(b"".join(chunks), Path(name).read_bytes())
        for path in ("/upload.key", "/config.json", "/wifi-secrets.txt", "/../icon-192.png", "/unknown.png"):
            self.assertTrue(self.app.handle("GET", path, b"", "local")[0].startswith("404"))

    def test_dashboard_encoding(self):
        self.addCleanup(os.chdir, os.getcwd())
        folder = self.enterContext(tempfile.TemporaryDirectory())
        os.chdir(folder)
        files = dict(prepare_files([DEVICE / "index.html"]))
        for name, data in files.items():
            Path(name).write_bytes(data)
        self.assertLess(len(files["index.html.gz"]), len(files["index.html"]) // 2)

        def get(path, accept, compressed):
            stream = io.BytesIO(("GET %s HTTP/1.1\r\nHost: 192.168.4.1\r\n"
                                 "Accept-Encoding: %s\r\n\r\n" % (path, accept)).encode())
            stream.recv = stream.read
            method, route, body, host, origin, use_gzip = http_io.read_request(stream)
            status, mime, payload, _ = self.app.handle(method, route, body, "local", host)
            client = Mock()
            http_io.respond(client, status, mime, payload, gzip=use_gzip)
            parts = [call.args[0] for call in client.sendall.call_args_list]
            headers = "".join(p for p in parts if isinstance(p, str))
            data = b"".join(p for p in parts if isinstance(p, bytes))
            self.assertIn("Content-Type: text/html\r\n", headers)
            self.assertIn("Content-Length: %d\r\n" % len(data), headers)
            self.assertIn("Vary: Accept-Encoding\r\n", headers)
            self.assertEqual("Content-Encoding: gzip\r\n" in headers, compressed)
            self.assertEqual(gzip.decompress(data) if compressed else data, files["index.html"])

        get("/", "gzip, deflate", True)
        get("/index.html?retry", "br, GZIP", True)
        get("/", "gzip;q=0, identity", False)
        get("/", "identity", False)
        Path("index.html.gz").unlink()
        get("/", "gzip", False)

    def test_manifest_and_icon_sizes(self):
        manifest = json.loads((DEVICE / "manifest.webmanifest").read_bytes())
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["start_url"], "./")
        self.assertEqual(manifest["scope"], "./")
        sizes = set()
        for icon in manifest["icons"]:
            name = icon["src"].removeprefix("./")
            self.assertEqual(http_io.ASSETS[name], "image/png")
            data = (DEVICE / name).read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            actual = "%dx%d" % struct.unpack(">II", data[16:24])
            self.assertEqual(actual, icon["sizes"])
            sizes.add((actual, icon.get("purpose", "any")))
        self.assertTrue({("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes)

    def test_full_update_fits_on_board(self):
        command = subprocess.check_output(["make", "-n", "upload-wifi"], cwd=ROOT, text=True)
        files = command.split("--wifi")[-1].split()[1:]
        self.assertTrue(set(http_io.ASSETS) <= set(files))
        sources = prepare_files(DEVICE / name for name in files)
        self.assertEqual({name for name, _ in sources}, set(ota.FILES))
        self.assertLessEqual(len(bundle(sources)) + 64, 256 * 1024)

    def test_pages_build_excludes_device_files_and_versions_the_worker(self):
        assets = build()
        self.assertEqual(set(assets), set(http_io.ASSETS) | {".nojekyll"})
        self.assertIn(b"data-hosted", assets["index.html"].split(b"<head>")[0])
        self.assertNotIn(b"__BUILD_ID__", assets["sw.js"])
        for name in http_io.ASSETS:
            if name != "sw.js":
                self.assertIn(name.encode(), assets["sw.js"])
        self.assertNotIn(b'href="/', assets["index.html"])

    def test_pages_origin_and_preflight(self):
        stream = io.BytesIO(b"OPTIONS /api HTTP/1.1\r\nHost: 10.0.0.3\r\n"
                            b"Origin: https://idoshahaf.github.io\r\n\r\n")
        stream.recv = stream.read
        method, path, _, host, origin, _ = http_io.read_request(stream)
        self.assertEqual(host, "10.0.0.3")
        self.assertTrue(http_io.allow_app(origin, method, path))
        for verb, url in (("GET", "/api"), ("POST", "/api"), ("GET", "/scan"), ("POST", "/wifi/ap")):
            self.assertTrue(http_io.allow_app(origin, verb, url))
            self.assertFalse(http_io.allow_app(origin + ".example.org", verb, url))
        for route in ("/wifi", "/update", "/config.json"):
            self.assertFalse(http_io.allow_app(origin, "POST", route))
        client = Mock()
        http_io.respond(client, "204 No Content", "text/plain", "", True)
        response = "".join(call.args[0] for call in client.sendall.call_args_list)
        self.assertIn("Access-Control-Allow-Origin: " + origin + "\r\n", response)
        self.assertIn("Access-Control-Allow-Private-Network: true", response)
        self.assertTrue(response.endswith("\r\n\r\n"))

    def test_automatic_clock_sync_only_sets_an_unset_clock(self):
        cfg = {"tz_offset_min": 120}
        stamp = 1797447540
        automatic = {"now": stamp, "sync_if_unset": True}

        def send(data):
            return self.app.handle("POST", "/api", json.dumps(data), "local", cfg=cfg)[0]

        with patch.object(self.app, "state", return_value={}), \
                patch.object(self.app.settings, "save") as save, \
                patch.object(self.app, "set_clock") as set_clock, \
                patch.object(self.app, "clock_set", return_value=False) as valid:
            self.assertEqual(send(automatic), "200 OK")
            set_clock.assert_called_once_with(stamp)
            valid.return_value = True  # Another tab synced before this POST arrived.
            self.assertEqual(send(automatic), "200 OK")
            set_clock.assert_called_once_with(stamp)
            set_clock.reset_mock()
            self.assertEqual(send({"now": stamp + 1}), "200 OK")
            for bad in ({"sync_if_unset": True}, {**automatic, "tz_offset_min": 0},
                        {**automatic, "now": False}, {**automatic, "sync_if_unset": False}):
                self.assertEqual(send(bad), "400 Bad Request")
            set_clock.assert_called_once_with(stamp + 1)
            save.assert_not_called()
            self.assertEqual(cfg, {"tz_offset_min": 120})
