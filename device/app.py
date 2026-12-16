import gc
import json
import os
import socket
import time

import machine
from machine import Pin

import settings
import wifi

UNIX_TO_2000 = 946684800  # MicroPython's epoch is 2000-01-01
# (pin, on_level): the on-board LED (GPIO2) is active low; external LEDs on
# D1 (GPIO5) and D2 (GPIO4) go pin -> resistor -> LED -> ground, so active high.
LEDS = [(Pin(2, Pin.OUT), 0), (Pin(5, Pin.OUT), 1), (Pin(4, Pin.OUT), 1)]


def set_leds(on):
    for pin, on_level in LEDS:
        pin.value(on_level if on else 1 - on_level)


set_leds(False)


def clock_set():
    return time.localtime()[0] >= 2024


def set_clock(unix_ts):
    tm = time.localtime(int(unix_ts) - UNIX_TO_2000)
    machine.RTC().datetime((tm[0], tm[1], tm[2], tm[6], tm[3], tm[4], tm[5], 0))


def local_time_str(offset_min):
    return "%04d-%02d-%02d %02d:%02d:%02d" % time.localtime(time.time() + offset_min * 60)[:6]


def state(cfg):
    connected = wifi.sta.isconnected()
    ap_ip = wifi.ap.ifconfig()[0] if wifi.ap.active() else None
    sta_ip = wifi.sta.ifconfig()[0] if connected else None
    return {
        "mode": "sta" if connected else "ap",
        "ip": sta_ip or ap_ip,
        "ap_ip": ap_ip,
        "ap_name": settings.AP_NAME,
        "ssid": wifi.connected_ssid if connected else "",
        "known": [entry["ssid"] for entry in cfg["wifi"]],
        "wifi_error": settings.get_wifi_error(),
        "led_enabled": cfg["led_enabled"],
        "blink_ms": cfg["blink_ms"],
        "wake_time": cfg["wake_time"],
        "tz_name": cfg["tz_name"],
        "tz_offset_min": cfg["tz_offset_min"],
        "clock_set": clock_set(),
        "device_time": local_time_str(cfg["tz_offset_min"]),
        "free_mem": gc.mem_free(),
    }


def apply(cfg, d):
    """Validate and merge device settings from the page."""
    if "led_enabled" in d:
        cfg["led_enabled"] = bool(d["led_enabled"])
    if "blink_ms" in d:
        cfg["blink_ms"] = max(50, min(5000, int(d["blink_ms"])))
    if "wake_time" in d:
        h, m = str(d["wake_time"]).split(":")
        h, m = int(h), int(m)
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError("bad wake_time")
        cfg["wake_time"] = "%02d:%02d" % (h, m)
    if "tz_name" in d:
        cfg["tz_name"] = str(d["tz_name"])[:40]
    if "tz_offset_min" in d:
        cfg["tz_offset_min"] = max(-840, min(840, int(d["tz_offset_min"])))
    if d.get("now"):
        set_clock(d["now"])


def json_response(status, data, reboot=False):
    return status, "application/json", json.dumps(data), reboot


def save_network(cfg, data, peer_ip):
    ssid = data["ssid"]
    password = data.get("password", "")
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32 or "\x00" in ssid:
        raise ValueError("Enter a network name of 1–32 bytes.")
    if not isinstance(password, str) or len(password.encode()) > 64 or "\x00" in password:
        raise ValueError("Invalid Wi-Fi password.")
    known = {entry["ssid"]: entry["password"] for entry in cfg["wifi"]}
    if not password and not data.get("open"):
        password = known.get(ssid, "")
    if not wifi.ap_has_client(peer_ip):
        return json_response("409 Conflict", {
            "error": "Connect to the setup access point to test Wi-Fi credentials."
        })

    previous = wifi.connected_ssid if wifi.sta.isconnected() else ""
    previous_password = known.get(previous)
    saved = False
    try:
        error = wifi.connect(ssid, password)
        if error:
            return json_response("422 Unprocessable Entity", {"error": error})
        known[ssid] = password
        cfg["wifi"] = [{"ssid": name, "password": key} for name, key in known.items()]
        settings.save(cfg)
        saved = True
        return json_response("200 OK", {"ok": True}, reboot=True)
    except OSError as exc:
        return json_response("500 Internal Server Error", {"error": "Could not save Wi-Fi: " + str(exc)})
    finally:
        if not saved:
            if previous_password is not None:
                wifi.connect(previous, previous_password)
            elif wifi.sta.isconnected():
                wifi.sta.disconnect()


def handle(method, path, body, peer_ip, host=""):
    """Return status, content type, payload, and whether to reboot."""
    # Phones probe different domains and paths. Always land on the AP's own
    # origin so the page can use the local API and enable credential testing.
    portal = None
    if wifi.ap_has_client(peer_ip):
        address = wifi.ap.ifconfig()[0]
        portal = "http://" + address + "/"
        if host and host != address:
            return "302 Found", "text/plain", portal, False
    if method == "GET" and path in ("/", "/index.html"):
        return "200 OK", "text/html", "index.html", False
    if path == "/scan" and method == "GET":
        try:
            entries = [{"ssid": ssid, "rssi": rssi, "secure": secure}
                       for ssid, (rssi, _, secure) in wifi.scan()[:20]]
            return json_response("200 OK", entries)
        except OSError as exc:
            return json_response("503 Service Unavailable", {"error": str(exc)})

    if path == "/wifi/ap" and method == "POST":
        try:
            wifi.start_ap()
        except (OSError, ValueError) as exc:
            return json_response("503 Service Unavailable", {"error": str(exc)})
        return json_response("200 OK", {"ap_ip": wifi.ap.ifconfig()[0]})
    cfg = settings.load()
    if path == "/wifi" and method == "POST":
        try:
            return save_network(cfg, json.loads(body), peer_ip)
        except (KeyError, TypeError, ValueError) as exc:
            return json_response("400 Bad Request", {"error": str(exc)})
    if path == "/api" and method == "GET":
        return "200 OK", "application/json", json.dumps(state(cfg)), False
    if path == "/api" and method == "POST":
        try:
            apply(cfg, json.loads(body))
            settings.save(cfg)
        except OSError as e:
            return "500 Error", "application/json", json.dumps({"ok": False, "error": "device could not write its config file (%s)" % e}), False
        except Exception as e:
            return "400 Bad Request", "application/json", json.dumps({"ok": False, "error": "invalid input: %s %s" % (type(e).__name__, e)}), False
        out = state(cfg)
        out["ok"] = True
        return json_response("200 OK", out)
    if portal and method in ("GET", "HEAD") and path not in ("/", "/index.html", "/favicon.ico"):
        return "302 Found", "text/plain", portal, False
    return "404 Not Found", "text/plain", "not found", False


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
    length = 0
    host = ""
    for line in lines[1:]:
        if line.lower().startswith("content-length:"):
            length = min(int(line.split(":", 1)[1]), 2048)
        elif line.lower().startswith("host:"):
            host = line.split(":", 1)[1].strip().split(":")[0]
    while len(body) < length:
        chunk = cl.recv(512)
        if not chunk:
            break
        body += chunk
    return method, path.split("?")[0], body, host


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


def run():
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", 80))
    srv.listen(2)
    srv.settimeout(0.05)
    print("serving on port 80")

    # Start broadcasting once we can answer the phone's connectivity check.
    try:
        wifi.start_ap()
    except (OSError, ValueError) as exc:
        print("Setup AP unavailable:", exc)

    mdns = None
    try:
        import mdns as mdns_mod
        mdns = mdns_mod.MDNS(settings.AP_NAME, wifi.sta.ifconfig()[0] if wifi.sta.isconnected() else wifi.ap.ifconfig()[0])
        print("mDNS:", settings.AP_NAME + ".local")
    except Exception as e:
        print("mDNS disabled:", e)

    cfg = settings.load()
    last = time.ticks_ms()
    lit = False
    while True:
        wifi.poll_ap()
        # --- LED blink (non-blocking) ---
        if cfg["led_enabled"]:
            if time.ticks_diff(time.ticks_ms(), last) >= cfg["blink_ms"]:
                lit = not lit
                set_leds(lit)
                last = time.ticks_ms()
        else:
            set_leds(False)

        if mdns:
            mdns.poll()
        if wifi.portal_dns:
            wifi.portal_dns.poll()

        # --- HTTP ---
        try:
            cl, peer = srv.accept()
        except OSError:
            continue
        print("conn from", peer)
        reboot = False
        try:
            cl.settimeout(3)
            method, path, body, host = read_request(cl)
            print(method, path)
            status, ctype, payload, reboot = handle(method, path, body, peer[0], host)
            respond(cl, status, ctype, payload)
        except Exception as e:
            print("request error:", e)
        finally:
            cl.close()
            gc.collect()
        if reboot:
            time.sleep(1)
            machine.reset()
        cfg = settings.load()
