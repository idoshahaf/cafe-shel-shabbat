"""HTTP request parsing and streaming responses for the ESP8266."""
import os

APP_ORIGIN = "https://idoshahaf.github.io"

# Only these public assets can be streamed from flash.
ASSETS = {
    "index.html": "text/html",
    "manifest.webmanifest": "application/manifest+json",
    "sw.js": "text/javascript",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "maskable.png": "image/png",
    "apple-touch-icon.png": "image/png",
}


def read_request(cl):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = cl.recv(512)
        if not chunk or len(data) > 4096:
            break
        data += chunk
    i = data.find(b"\r\n\r\n")
    if i < 0:
        i = len(data)
    head, body = data[:i], data[i + 4:]
    lines = head.decode().split("\r\n")
    method, path, _ = lines[0].split(" ", 2)
    path = path.split("?")[0]
    length = 0
    host = origin = ""
    gzip = False
    for line in lines[1:]:
        lower = line.lower()
        if lower.startswith("content-length:"):
            length = int(line.split(":", 1)[1])
        elif lower.startswith("host:"):
            host = line.split(":", 1)[1].strip().split(":")[0]
        elif lower.startswith("origin:"):
            origin = line.split(":", 1)[1].strip()
        elif lower.startswith("accept-encoding:") and path in ("/", "/index.html"):
            # Only use an explicit, unqualified gzip token (never gzip;q=0).
            gzip = any(item.strip() == "gzip" for item in lower[16:].split(","))
    if path == "/update" and method == "POST" and 0 <= length <= 256 * 1024:
        # Stream updates directly to flash instead of buffering them in RAM.
        return method, path, (length, body), host, origin, gzip
    if length < 0 or length > 2048:
        return method, path, None, host, origin, gzip
    while len(body) < length:
        chunk = cl.recv(512)
        if not chunk:
            break
        body += chunk
    return method, path, body, host, origin, gzip


def allow_app(origin, method, path):
    # Wi-Fi credentials and code uploads remain outside the hosted app.
    return origin == APP_ORIGIN and (
        (path == "/api" and method in ("GET", "POST", "OPTIONS")) or
        (path == "/scan" and method in ("GET", "OPTIONS")) or
        (path == "/wifi/ap" and method in ("POST", "OPTIONS")))


def respond(cl, status, ctype, payload, cors=False, gzip=False):
    if status == "302 Found":
        cl.sendall("HTTP/1.0 302 Found\r\nLocation: %s\r\nContent-Length: 0\r\n"
                   "Cache-Control: no-store\r\nConnection: close\r\n\r\n" % payload)
        return
    is_file = isinstance(payload, str) and payload in ASSETS
    encoding = ""
    if payload == "index.html":
        encoding = "Vary: Accept-Encoding\r\n"
        if gzip:
            try:
                os.stat("index.html.gz")
            except OSError:
                pass  # Plain HTML also works on boards without a compressed copy.
            else:
                payload = "index.html.gz"
                encoding += "Content-Encoding: gzip\r\n"
    if is_file:
        size = os.stat(payload)[6]
    else:
        if isinstance(payload, str):
            payload = payload.encode()
        size = len(payload)
    cache = "public, max-age=86400" if ctype == "image/png" else "no-store"
    cl.sendall("HTTP/1.0 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nCache-Control: %s\r\n" % (status, ctype, size, cache))
    if cors:
        cl.sendall("Access-Control-Allow-Origin: " + APP_ORIGIN + "\r\nVary: Origin\r\n")
        if status == "204 No Content":
            cl.sendall("Access-Control-Allow-Methods: GET, POST\r\nAccess-Control-Allow-Headers: Content-Type\r\n"
                       "Access-Control-Allow-Private-Network: true\r\nAccess-Control-Max-Age: 600\r\n")
    cl.sendall(encoding + "Connection: close\r\n\r\n")
    if is_file:
        with open(payload, "rb") as f:
            while True:
                chunk = f.read(512)
                if not chunk:
                    break
                cl.sendall(chunk)
    elif size:
        cl.sendall(payload)
