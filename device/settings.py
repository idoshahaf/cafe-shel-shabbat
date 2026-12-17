import json
import os

from days import DAY_TYPES

AP_NAME = "cafe-shel-shabbat"
AP_SECRETS = "wifi-secrets.txt"
FILE = "config.json"

DEFAULTS = {
    "wifi": [],
    "status_led": "onboard",
    "wake_time": "07:00",
    "rules": [],
    "warmup_s": 30,
    "espresso_pin": "D1",
    "output_mode": "active_low",
    "tz_name": "",
    "tz_offset_min": 0,
}


load_error = False


def load():
    global load_error
    load_error = False
    cfg = dict(DEFAULTS)
    cfg["wifi"] = []
    cfg["rules"] = []
    try:
        with open(FILE) as f:
            saved = json.load(f)
        if not isinstance(saved, dict):
            raise ValueError
        for key in cfg:
            if key in saved:
                cfg[key] = saved[key]
        if "status_led" not in saved and saved.get("led_enabled") is False:
            cfg["status_led"] = "off"
        # The old wake time was only a preference. Never arm it on upgrade.
        if "rules" not in saved and "wake_time" in saved:
            cfg["rules"] = [{"name": "", "time": cfg["wake_time"], "drink": "espresso",
                             "days": list(DAY_TYPES), "enabled": False}]
    except OSError as exc:
        load_error = not exc.args or exc.args[0] != 2  # Missing on first boot.
    except ValueError:
        load_error = True

    # Older installations store one credential as an object.
    wifi = cfg["wifi"]
    if isinstance(wifi, dict):
        wifi = [{"ssid": wifi["ssid"], "password": wifi.get("password", "")}] if wifi.get("ssid") else []
    cfg["wifi"] = wifi
    return cfg


def save(cfg):
    global load_error
    with open(FILE + ".tmp", "w") as f:
        json.dump(cfg, f)
    # The bundled firmware uses LittleFS, which can replace the old file atomically.
    os.rename(FILE + ".tmp", FILE)
    load_error = False


WIFI_ERR = "wifi_error.json"


def set_wifi_error(ssid, error):
    try:
        with open(WIFI_ERR, "w") as f:
            json.dump({"ssid": ssid, "error": error}, f)
    except OSError:
        pass


def get_wifi_error():
    try:
        with open(WIFI_ERR) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def clear_wifi_error():
    try:
        os.remove(WIFI_ERR)
    except OSError:
        pass
