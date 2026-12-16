"""HTTP request parsing and streaming responses for the ESP8266."""
import os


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
    host = ""
    for line in lines[1:]:
        if line.lower().startswith("content-length:"):
            length = int(line.split(":", 1)[1])
        elif line.lower().startswith("host:"):
            host = line.split(":", 1)[1].strip().split(":")[0]
    if path == "/update" and method == "POST" and 0 <= length <= 256 * 1024:
        # Stream updates directly to flash instead of buffering them in RAM.
        return method, path, (length, body), host
    if length < 0 or length > 2048:
        return method, path, None, host
    while len(body) < length:
        chunk = cl.recv(512)
        if not chunk:
            break
        body += chunk
    return method, path, body, host


def respond(cl, status, ctype, payload):
    if status == "302 Found":
        cl.sendall("HTTP/1.0 302 Found\r\nLocation: %s\r\nContent-Length: 0\r\n"
                   "Cache-Control: no-store\r\nConnection: close\r\n\r\n" % payload)
        return
    is_file = isinstance(payload, str) and payload.endswith(".html")
    if is_file:
        size = os.stat(payload)[6]
    else:
        if isinstance(payload, str):
            payload = payload.encode()
        size = len(payload)
    cl.sendall("HTTP/1.0 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n" % (status, ctype, size))
    if is_file:
        with open(payload, "rb") as f:
            while True:
                chunk = f.read(512)
                if not chunk:
                    break
                cl.sendall(chunk)
    else:
        cl.sendall(payload)
