import gc
import json
import os
import socket
import time

import machine
import network
from machine import Pin

import settings

UNIX_TO_2000 = 946684800  # MicroPython's epoch is 2000-01-01
# (pin, on_level): the on-board LED (GPIO2) is active low; external LEDs on
# D1 (GPIO5) and D2 (GPIO4) go pin -> resistor -> LED -> ground, so active high.
LEDS = [(Pin(2, Pin.OUT), 0), (Pin(5, Pin.OUT), 1), (Pin(4, Pin.OUT), 1)]


def set_leds(on):
    for pin, on_level in LEDS:
        pin.value(on_level if on else 1 - on_level)


set_leds(False)


def sta_connected():
    return network.WLAN(network.STA_IF).isconnected()


def active_ip():
    sta = network.WLAN(network.STA_IF)
    return (sta if sta.isconnected() else network.WLAN(network.AP_IF)).ifconfig()[0]


def clock_set():
    return time.localtime()[0] >= 2024


def set_clock(unix_ts):
    tm = time.localtime(int(unix_ts) - UNIX_TO_2000)
    machine.RTC().datetime((tm[0], tm[1], tm[2], tm[6], tm[3], tm[4], tm[5], 0))


def local_time_str(offset_min):
    return "%04d-%02d-%02d %02d:%02d:%02d" % time.localtime(time.time() + offset_min * 60)[:6]


def state(cfg):
    sta = sta_connected()
    ifc = network.WLAN(network.STA_IF if sta else network.AP_IF).ifconfig()
    return {
        "mode": "sta" if sta else "ap",
        "ip": ifc[0],
        "ap_name": settings.AP_NAME,
        "ssid": cfg["wifi"]["ssid"],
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
    """Validate and merge fields from the page. Returns True if Wi-Fi changed."""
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
    wifi = d.get("wifi")
    changed = False
    if wifi and "ssid" in wifi:
        old = cfg["wifi"]
        ssid, pw = str(wifi["ssid"]), str(wifi.get("password", ""))
        if ssid != old["ssid"] or pw:
            cfg["wifi"] = {"ssid": ssid, "password": pw if (pw or ssid != old["ssid"]) else old["password"]}
            changed = True
    return changed


def scan():
    """Visible networks, strongest first, one entry per SSID."""
    sta = network.WLAN(network.STA_IF)
    was_active = sta.active()
    sta.active(True)
    try:
        found = sta.scan()
    finally:
        if not was_active:
            sta.active(False)
    best = {}
    for ssid, _, _, rssi, auth, _ in found:
        name = ssid.decode("utf-8", "ignore")
        if name and (name not in best or rssi > best[name][0]):
            best[name] = (rssi, auth != 0)
    out = [{"ssid": n, "rssi": v[0], "secure": v[1]} for n, v in best.items()]
    out.sort(key=lambda e: -e["rssi"])
    return out[:20]


def handle(method, path, body):
    """Returns (status, content_type, payload, reboot). payload is bytes or a file path."""
    cfg = settings.load()
    if method == "GET" and path in ("/", "/index.html"):
        return "200 OK", "text/html", "index.html", False
    if path == "/scan" and method == "GET":
        try:
            return "200 OK", "application/json", json.dumps(scan()), False
        except Exception as e:
            return "500 Error", "application/json", json.dumps({"error": str(e)}), False
    if path == "/api" and method == "GET":
        return "200 OK", "application/json", json.dumps(state(cfg)), False
    if path == "/api" and method == "POST":
        try:
            changed = apply(cfg, json.loads(body))
            settings.save(cfg)
        except OSError as e:
            return "500 Error", "application/json", json.dumps({"ok": False, "error": "device could not write its config file (%s)" % e}), False
        except Exception as e:
            return "400 Bad Request", "application/json", json.dumps({"ok": False, "error": "invalid input: %s %s" % (type(e).__name__, e)}), False
        out = state(cfg)
        out["ok"] = True
        out["reboot"] = changed
        return "200 OK", "application/json", json.dumps(out), changed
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
    for line in lines[1:]:
        if line.lower().startswith("content-length:"):
            length = min(int(line.split(":", 1)[1]), 2048)
    while len(body) < length:
        chunk = cl.recv(512)
        if not chunk:
            break
        body += chunk
    return method, path.split("?")[0], body


def respond(cl, status, ctype, payload):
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

    mdns = None
    try:
        import mdns as mdns_mod
        mdns = mdns_mod.MDNS(settings.AP_NAME, active_ip())
        print("mDNS:", settings.AP_NAME + ".local")
    except Exception as e:
        print("mDNS disabled:", e)

    cfg = settings.load()
    last = time.ticks_ms()
    lit = False
    while True:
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

        # --- HTTP ---
        try:
            cl, _ = srv.accept()
        except OSError:
            continue
        print("conn from", _)
        reboot = False
        try:
            cl.settimeout(3)
            method, path, body = read_request(cl)
            print(method, path)
            status, ctype, payload, reboot = handle(method, path, body)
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
