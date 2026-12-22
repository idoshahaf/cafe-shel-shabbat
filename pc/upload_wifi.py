"""Send a batch of application files to the ESP's /update endpoint."""
import hashlib
import hmac
import http.client
import json
import struct
import time


def bundle(sources):
    records = bytearray()
    names = set()
    for name, data in sources:
        allowed = name == "index.html.gz" or name.endswith((".py", ".mpy", ".html", ".png", ".webmanifest", ".js"))
        if not allowed or name in names or not data:
            raise ValueError(f"Cannot upload {name} over Wi-Fi")
        names.add(name)
        raw = name.encode("ascii")
        records.extend(struct.pack(">BI", len(raw), len(data)))
        records.extend(raw)
        records.extend(data)
    if not records or len(records) + 64 > 256 * 1024:
        raise ValueError("Expected 1–262080 bytes of application files")
    return records


def request(host, path, body=None):
    conn = http.client.HTTPConnection(host, timeout=10)
    try:
        conn.request("GET" if body is None else "POST", path, body=body)
        response = conn.getresponse()
        data = response.read(4096)
        if response.status == 404:
            raise ValueError("No Wi-Fi updater found. Run make upload over USB first.")
        if response.status != 200:
            raise ValueError(f"HTTP {response.status} {data[:160].decode(errors='replace')}")
        return data
    finally:
        conn.close()


def send(host, sources, key):
    if len(key) != 32:
        raise ValueError("Expected a 32-byte upload.key")
    records = bundle(sources)
    challenge = request(host, "/update")
    if len(challenge) != 48:
        raise ValueError("No valid upload challenge. Check HOST and install over USB first.")
    nonce = challenge[:16]
    if not hmac.compare_digest(challenge[16:], hmac.digest(key, b"hello" + nonce, "sha256")):
        raise ValueError("Device did not authenticate. Check HOST and upload.key.")
    digest = hashlib.sha256(records).digest()
    tag = hmac.digest(key, b"put" + nonce + digest, "sha256")
    receipt = request(host, "/update", digest + tag + records)
    expected = hmac.digest(key, b"ok" + nonce + digest, "sha256")
    if not hmac.compare_digest(receipt, expected):
        raise ValueError("The device did not confirm this upload")


def upload(host, sources, key_path):
    if not key_path.is_file():
        raise SystemExit("Missing upload.key. Run make upload over USB first.")
    try:
        send(host, sources, key_path.read_bytes())
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise SystemExit(f"Upload to {host} failed: {exc}") from None
    print(f"Board verified {len(sources)} files. Waiting for restart…", flush=True)
    time.sleep(3)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            if json.loads(request(host, "/api")).get("ap_name") == "cafe-shel-shabbat":
                print(f"Dashboard online at http://{host}/")
                return
        except (OSError, ValueError, http.client.HTTPException):
            pass
        time.sleep(2)
    raise SystemExit("Upload accepted but dashboard unavailable after reboot. Check the IP or USB log.")
