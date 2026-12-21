"""Run python pc/preview.py to try the device dashboard without an ESP."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
DEVICE = HERE.parent / "device"


class Preview(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            page = (DEVICE / "index.html").read_text(encoding="utf-8")
            # Load before the dashboard makes its first API request.
            page = page.replace("<script>", '<script src="/preview.js"></script>\n<script>', 1)
            data, mime = page.encode(), "text/html; charset=utf-8"
        elif path == "/preview.js":
            data, mime = (HERE / "preview.js").read_bytes(), "text/javascript"
        elif path in ("/icon-192.png", "/icon-512.png", "/maskable.png", "/apple-touch-icon.png"):
            data, mime = (DEVICE / path[1:]).read_bytes(), "image/png"
        elif path == "/manifest.webmanifest":
            data, mime = (DEVICE / path[1:]).read_bytes(), "application/manifest+json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "connect-src 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8766), Preview) as server:
        print("Dashboard preview at http://127.0.0.1:8766/", flush=True)
        server.serve_forever()
