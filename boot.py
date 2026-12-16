# Start networking before main.py launches the app.
import gc

import settings
import wifi


def sync_ntp():
    try:
        import ntptime
        ntptime.timeout = 3
        ntptime.settime()
        print("NTP ok")
    except Exception as e:
        print("NTP failed:", e)


# Stop any SDK auto-connect before choosing a saved network ourselves.
wifi.ap.active(False)
if wifi.sta.active():
    wifi.sta.disconnect()
wifi.connect_known(settings.load()["wifi"])
if wifi.sta.isconnected():
    sync_ntp()
gc.collect()
