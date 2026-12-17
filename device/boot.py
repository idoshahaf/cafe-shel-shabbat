# Start networking before main.py launches the app.
import gc
import os
import machine
from machine import Pin

# Release both button lines before network startup, including on soft resets.
Pin(5, Pin.IN)
Pin(4, Pin.IN)

# Resume interrupted installs before importing any application modules.
# LittleFS replaces each file atomically, so a missing .new was already moved.
if "update.ready" in os.listdir():
    with open("update.ready") as journal:
        for line in journal:
            name = line.strip()
            if name + ".new" in os.listdir():
                os.rename(name + ".new", name)
    os.remove("update.ready")
    machine.reset()  # Run the updated boot.py too.

import settings
import indicator

cfg = settings.load()
indicator.show(cfg["status_led"], indicator.STARTING)
known = cfg["wifi"]
del cfg
gc.collect()
import wifi


def sync_ntp():
    try:
        import ntptime
        ntptime.timeout = 3
        ntptime.settime()
        print("NTP ok")
    except Exception as e:
        wifi.ntp_error = type(e).__name__ + " " + str(e)
        print("NTP failed:", wifi.ntp_error)


# Stop any SDK auto-connect before choosing a saved network ourselves.
wifi.ap.active(False)
if wifi.sta.active():
    wifi.sta.disconnect()
wifi.connect_known(known)
del known
if wifi.sta.isconnected():
    sync_ntp()
gc.collect()
