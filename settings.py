import json
import os

AP_NAME = "goy-shel-shabbat"
AP_PASSWORD = ""  # empty = open network; set 8+ chars to use WPA2
FILE = "config.json"

DEFAULTS = {
    "wifi": {"ssid": "", "password": ""},
    "led_enabled": True,
    "blink_ms": 500,
    "wake_time": "07:00",
    "tz_name": "",
    "tz_offset_min": 0,
}


def load():
    cfg = {}
    for k, v in DEFAULTS.items():
        cfg[k] = dict(v) if isinstance(v, dict) else v
    try:
        with open(FILE) as f:
            saved = json.load(f)
        for k in cfg:
            if k in saved:
                if isinstance(cfg[k], dict):
                    cfg[k].update(saved[k])
                else:
                    cfg[k] = saved[k]
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg):
    with open(FILE + ".tmp", "w") as f:
        json.dump(cfg, f)
    try:
        os.remove(FILE)
    except OSError:
        pass
    os.rename(FILE + ".tmp", FILE)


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
