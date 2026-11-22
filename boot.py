# Runs on every boot: load config, try to join the saved Wi-Fi, otherwise
# start our own access point. main.py then serves the app in either mode.
import gc
import time

import network

import settings

JOIN_TIMEOUT_S = 15


def start_ap():
    network.WLAN(network.STA_IF).active(False)
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    if settings.AP_PASSWORD:
        ap.config(essid=settings.AP_NAME, authmode=network.AUTH_WPA_WPA2_PSK,
                  password=settings.AP_PASSWORD)
    else:
        ap.config(essid=settings.AP_NAME, authmode=network.AUTH_OPEN)
    print("AP mode:", settings.AP_NAME, ap.ifconfig()[0])


def why(status):
    if status == network.STAT_WRONG_PASSWORD:
        return "wrong password"
    if status == network.STAT_NO_AP_FOUND:
        return "network not found (out of range, or the name is wrong)"
    if status == network.STAT_CONNECT_FAIL:
        return "the router refused the connection"
    return "timed out after %d seconds (no response from the router)" % JOIN_TIMEOUT_S


def connect_sta(ssid, password):
    """Returns None on success, or a human-readable failure reason."""
    network.WLAN(network.AP_IF).active(False)  # ESP8266 enables the AP by default
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    try:
        sta.config(dhcp_hostname=settings.AP_NAME)
    except Exception:
        pass
    sta.connect(ssid, password)
    for i in range(JOIN_TIMEOUT_S * 10):
        if sta.isconnected():
            print("STA mode:", ssid, sta.ifconfig()[0])
            return None
        # after a short grace period, a definite failure status ends the wait early
        if i > 20 and sta.status() in (network.STAT_WRONG_PASSWORD,
                                       network.STAT_NO_AP_FOUND,
                                       network.STAT_CONNECT_FAIL):
            break
        time.sleep_ms(100)
    reason = why(sta.status())
    sta.active(False)
    return reason


def sync_ntp():
    try:
        import ntptime
        ntptime.timeout = 3
        ntptime.settime()  # sets the RTC to UTC
        print("NTP ok")
    except Exception as e:
        print("NTP failed:", e)


cfg = settings.load()
ssid = cfg["wifi"]["ssid"]
error = None
if ssid:
    error = connect_sta(ssid, cfg["wifi"]["password"])
if ssid and error is None:
    settings.clear_wifi_error()
    sync_ntp()
else:
    if error:
        print("Could not join", ssid + ":", error)
        settings.set_wifi_error(ssid, error)
    else:
        print("No Wi-Fi config")
    start_ap()
gc.collect()
