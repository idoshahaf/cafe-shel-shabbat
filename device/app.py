import gc
import json
import socket
import time

import machine

import indicator
import settings
import wifi
# Reclaim parser memory between modules on the ESP8266.
gc.collect()
from http_io import ASSETS, allow_app, read_request, respond
gc.collect()
import brew

UNIX_TO_2000 = 946684800  # MicroPython's epoch is 2000-01-01
CLOCK_UNSET = "Device clock unset."


def clock_set():
    return time.localtime()[0] >= 2024


def blocker(cfg, scheduler):
    if not clock_set():
        return CLOCK_UNSET
    if settings.load_error:
        return "Could not load the saved settings."
    if scheduler is not None:
        if scheduler.last_run is None:
            return "Cannot read the last scheduled start."
        if scheduler.write_failed:
            return "Cannot save the last scheduled start."
        if scheduler.last_run > time.time() // 60 + cfg["tz_offset_min"]:
            return "The clock is behind the last scheduled start."
    return None


def set_clock(unix_ts):
    tm = time.localtime(int(unix_ts) - UNIX_TO_2000)
    machine.RTC().datetime((tm[0], tm[1], tm[2], tm[6], tm[3], tm[4], tm[5], 0))


def state(cfg, scheduler=None):
    local = time.gmtime(time.time() + cfg["tz_offset_min"] * 60)
    connected = wifi.sta.isconnected()
    ap_ip = wifi.ap.ifconfig()[0] if wifi.ap.active() else None
    sta_ip = wifi.sta.ifconfig()[0] if connected else None
    result = {
        "mode": "sta" if connected else "ap",
        "ip": sta_ip or ap_ip,
        "ap_ip": ap_ip,
        "ap_name": settings.AP_NAME,
        "ssid": wifi.connected_ssid if connected else "",
        "known": [entry["ssid"] for entry in cfg["wifi"]],
        "wifi_error": settings.get_wifi_error(),
        "status_led": cfg["status_led"],
        "blocker": blocker(cfg, scheduler),
        "wake_time": cfg["wake_time"],
        "rules": cfg["rules"],
        "max_rules": brew.MAX_RULES,
        "warmup_s": cfg["warmup_s"],
        "espresso_pin": cfg["espresso_pin"],
        "output_mode": cfg["output_mode"],
        "tz_name": cfg["tz_name"],
        "tz_offset_min": cfg["tz_offset_min"],
        "clock_set": clock_set(),
        "device_time": "%04d-%02d-%02d %02d:%02d:%02d" % local[:6],
        "free_mem": gc.mem_free(),
    }
    if not result["clock_set"]:
        result["ntp_error"] = wifi.ntp_error
        result["sync_if_unset"] = True
    if scheduler is not None:
        # The run record is written before the wake pulse, not after brewing.
        result["scheduler_ready"] = result["blocker"] is None
        if scheduler.last_run is not None and scheduler.last_run >= 0:
            started = time.gmtime(scheduler.last_run * 60)
            result["last_rule_start"] = "%04d-%02d-%02d %02d:%02d" % started[:5]
    return result


def apply(cfg, d):
    """Validate and merge device settings from the page."""
    if not isinstance(d, dict):
        raise ValueError("Expected a settings object.")
    if "rules" in d:
        cfg["rules"] = brew.validate_rules(d["rules"])
    if "warmup_s" in d:
        delay = d["warmup_s"]
        if type(delay) is not int or not 1 <= delay <= 300:
            raise ValueError("Warm-up must be between 1 and 300 seconds.")
        cfg["warmup_s"] = delay
    if "espresso_pin" in d:
        if d["espresso_pin"] not in ("D1", "D2"):
            raise ValueError("Choose D1 or D2 for Espresso.")
        cfg["espresso_pin"] = d["espresso_pin"]
    if "output_mode" in d:
        if d["output_mode"] not in ("active_low", "active_high"):
            raise ValueError("Choose active-low or active-high output.")
        cfg["output_mode"] = d["output_mode"]
    if "status_led" in d:
        target = d["status_led"]
        if not isinstance(target, str) or (target != "off" and target not in indicator.PINS):
            raise ValueError("Choose a status LED from the list.")
        cfg["status_led"] = target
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


def json_response(status, data, reboot=False):
    return status, "application/json", json.dumps(data), reboot


def forget_network(cfg, ssid):
    remaining = [entry for entry in cfg["wifi"] if entry["ssid"] != ssid]
    if len(remaining) == len(cfg["wifi"]):
        return json_response("404 Not Found", {"error": "That network is no longer saved."})
    # Publish the change in RAM only after config.json has been replaced.
    updated = dict(cfg)
    updated["wifi"] = remaining
    settings.save(updated)
    cfg["wifi"] = remaining
    error = settings.get_wifi_error()
    if error and error.get("ssid") == ssid:
        settings.clear_wifi_error()
    restart = ssid == wifi.connected_ssid
    return json_response("200 OK", {
        "known": [entry["ssid"] for entry in remaining], "restart": restart,
    }, reboot=restart)


def save_network(cfg, data):
    ssid = data["ssid"]
    password = data.get("password", "")
    if not isinstance(password, str) or len(password.encode()) > 64 or "\x00" in password:
        raise ValueError("Invalid Wi-Fi password.")
    known = {entry["ssid"]: entry["password"] for entry in cfg["wifi"]}
    if not password and not data.get("open"):
        password = known.get(ssid, "")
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


def handle(method, path, body, peer_ip, host="", cfg=None, scheduler=None):
    """Return status, content type, payload, and whether to reboot."""
    # Phones probe different domains and paths. Always land on the AP's own
    # origin so the page can use the local API and enable credential testing.
    portal = None
    if wifi.ap_has_client(peer_ip):
        address = wifi.ap.ifconfig()[0]
        portal = "http://" + address + "/"
        if host and host != address:
            return "302 Found", "text/plain", portal, False
    if method == "GET" and path.startswith("/"):
        name = "index.html" if path == "/" else path[1:]
        if name == "favicon.ico":
            name = "icon-192.png"
        if name in ASSETS:
            return "200 OK", ASSETS[name], name, False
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
    if cfg is None:
        cfg = settings.load()
    if path == "/wifi" and method in ("POST", "DELETE"):
        if not portal:
            return json_response("409 Conflict", {
                "error": "Join the setup access point to manage saved networks."
            })
        try:
            data = json.loads(body)
            ssid = data.get("ssid") if isinstance(data, dict) else None
            if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32 or "\x00" in ssid:
                raise ValueError("Enter a network name of 1–32 bytes.")
            if method == "DELETE":
                return forget_network(cfg, ssid)
            return save_network(dict(cfg), data)
        except (KeyError, TypeError, ValueError) as exc:
            return json_response("400 Bad Request", {"error": str(exc)})
        except OSError as exc:
            return json_response("500 Internal Server Error", {"error": "Could not update Wi-Fi: " + str(exc)})
    if path == "/api" and method == "GET":
        return "200 OK", "application/json", json.dumps(state(cfg, scheduler)), False
    if path == "/api" and method == "POST":
        try:
            changes = json.loads(body)
            if isinstance(changes, dict) and ("now" in changes or "sync_if_unset" in changes):
                # Clock sync is a separate action and never writes config.json.
                automatic = changes.get("sync_if_unset") is True
                if len(changes) != (2 if automatic else 1) or type(changes.get("now")) is not int:
                    raise ValueError("Send the browser timestamp on its own.")
                # Another browser may have set the clock since the last GET.
                if not automatic or not clock_set():
                    set_clock(changes["now"])
            else:
                # Keep the running schedule intact until validation and save succeed.
                updated = dict(cfg)
                apply(updated, changes)
                if scheduler and scheduler.pending and updated["output_mode"] != cfg["output_mode"]:
                    return json_response("409 Conflict", {"error": "Wait until brewing ends to change the output mode."})
                settings.save(updated)
                cfg.update(updated)
        except OSError as e:
            return "500 Error", "application/json", json.dumps({"ok": False, "error": "device could not write its config file (%s)" % e}), False
        except Exception as e:
            return "400 Bad Request", "application/json", json.dumps({"ok": False, "error": "invalid input: %s %s" % (type(e).__name__, e)}), False
        out = state(cfg, scheduler)
        out["ok"] = True
        return json_response("200 OK", out)
    if portal and method in ("GET", "HEAD") and path not in ("/", "/index.html", "/favicon.ico"):
        return "302 Found", "text/plain", portal, False
    return "404 Not Found", "text/plain", "not found", False


def _brew_started(cfg):
    # Start the fade before the blocking wake pulse.
    indicator.show(cfg["status_led"], indicator.BREWING)


def poll_scheduler(cfg, scheduler):
    scheduler.poll(cfg, _brew_started)
    # The second pulse has already been released when poll returns.
    reason = blocker(cfg, scheduler)
    if reason:
        state = indicator.CLOCK_ERROR if reason == CLOCK_UNSET else indicator.BLOCKED
    else:
        state = indicator.BREWING if scheduler.pending else indicator.READY
    indicator.show(cfg["status_led"], state)


def run():
    gc.collect()
    scheduler = brew.Scheduler()
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", 80))
    srv.listen(2)
    srv.settimeout(0.05)
    print("serving on port 80")

    # If offline, start setup only once we can answer the phone's probes.
    wifi.poll_ap()

    gc.collect()
    mdns = None
    try:
        import mdns as mdns_mod
        mdns = mdns_mod.MDNS(settings.AP_NAME, wifi.sta.ifconfig()[0] if wifi.sta.isconnected() else wifi.ap.ifconfig()[0])
        print("mDNS:", settings.AP_NAME + ".local")
    except Exception as e:
        print("mDNS disabled:", e)

    cfg = settings.load()
    while True:
        poll_scheduler(cfg, scheduler)
        wifi.poll_ap()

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
            method, path, body, host, origin, gzip = read_request(cl)
            print(method, path)
            cors = allow_app(origin, method, path)
            if origin and not cors and origin != "http://" + host:
                status, ctype, payload = "403 Forbidden", "text/plain", "Origin not allowed"
            elif cors and method == "OPTIONS":
                status, ctype, payload = "204 No Content", "text/plain", ""
            elif body is None:
                status, ctype, payload, reboot = json_response("413 Payload Too Large", {"error": "Settings too large."})
            elif scheduler.pending and path in ("/wifi", "/scan", "/update"):
                status, ctype, payload, reboot = json_response("409 Conflict", {"error": "Try again after brewing."})
            elif path == "/update" and method in ("GET", "POST"):
                gc.collect()
                import ota
                status, ctype, payload, reboot = ota.handle(method, cl, body)
            else:
                status, ctype, payload, reboot = handle(method, path, body, peer[0], host, cfg, scheduler)
            respond(cl, status, ctype, payload, cors, gzip)
        except Exception as e:
            print("request error:", e)
        finally:
            cl.close()
            body = payload = None
            gc.collect()
        if reboot:
            time.sleep(1)
            machine.reset()
