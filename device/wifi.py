"""Manage the ESP8266 station and its password-protected setup AP."""
import time

import network

import settings

AP_WINDOW_MS = 5 * 60 * 1000
JOIN_TIMEOUT_MS = 15000
JOIN_ERRORS = {
    network.STAT_WRONG_PASSWORD: "wrong password",
    network.STAT_NO_AP_FOUND: "network not found",
    network.STAT_CONNECT_FAIL: "the router refused the connection",
}

sta = network.WLAN(network.STA_IF)
ap = network.WLAN(network.AP_IF)
connected_ssid = ""
ntp_error = None
_ap_deadline = None
_next_ap_check = None
portal_dns = None


def start_ap():
    global _ap_deadline, portal_dns
    if ap.active():
        return
    try:
        with open(settings.AP_SECRETS) as f:
            password = f.read().rstrip("\r\n")
        if not 8 <= len(password) <= 63 or any(not 32 <= ord(c) <= 126 for c in password):
            raise ValueError("AP password must contain 8-63 printable ASCII characters")
        ap.active(True)
        ap.config(essid=settings.AP_NAME, authmode=network.AUTH_WPA2_PSK,
                  password=password)
    except Exception:
        ap.active(False)
        raise
    _ap_deadline = time.ticks_add(time.ticks_ms(), AP_WINDOW_MS)
    address = ap.ifconfig()[0]
    print("AP mode:", settings.AP_NAME, address)
    try:
        from captive import PortalDNS
        portal_dns = PortalDNS(address)
        print("Portal DNS listening on", address)
    except (ImportError, OSError, MemoryError) as exc:
        print("Portal DNS unavailable:", exc)


def ap_has_client(ip=None):
    if not ap.active():
        return False
    stations = ap.status("stations")
    if ip is None:
        return bool(stations)
    return any(address == ip for _, address in stations)


def poll_ap():
    global _ap_deadline, _next_ap_check, portal_dns
    now = time.ticks_ms()
    if _next_ap_check is not None and time.ticks_diff(now, _next_ap_check) < 0:
        return
    _next_ap_check = time.ticks_add(now, 1000)
    if not ap.active():
        # The ESP8266 can route outgoing mDNS multicast to the setup AP
        # instead of the joined network when both interfaces are active.
        if not sta.isconnected():
            try:
                start_ap()
            except (OSError, ValueError) as exc:
                print("Setup AP unavailable:", exc)
                _next_ap_check = time.ticks_add(now, 15000)
        return
    if ap_has_client():
        _ap_deadline = time.ticks_add(now, AP_WINDOW_MS)
    elif sta.isconnected() and time.ticks_diff(now, _ap_deadline) >= 0:
        if portal_dns:
            portal_dns.close()
            portal_dns = None
        ap.active(False)


def scan():
    """Return one entry per visible SSID in descending RSSI order."""
    was_active = sta.active()
    if not was_active:
        sta.active(True)
    try:
        found = sta.scan()
    finally:
        if not was_active:
            sta.active(False)
    best = {}
    for raw_ssid, bssid, _, rssi, auth, _ in found:
        try:
            ssid = raw_ssid.decode("utf-8")
        except UnicodeError:
            continue
        if ssid and (ssid not in best or rssi > best[ssid][0]):
            best[ssid] = (rssi, bssid, auth != 0)
    return sorted(best.items(), key=lambda item: -item[1][0])


def connect(ssid, password, bssid=None):
    """Return an error string unless the station gets an IP address."""
    global connected_ssid
    connected_ssid = ""
    try:
        if not sta.active():
            sta.active(True)
        sta.disconnect()
        network.hostname(settings.AP_NAME)
        sta.connect(ssid, password, bssid=bssid)
        started = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), started) < JOIN_TIMEOUT_MS:
            if sta.isconnected():
                connected_ssid = ssid
                return None
            error = JOIN_ERRORS.get(sta.status())
            if error and time.ticks_diff(time.ticks_ms(), started) >= 2000:
                break
            time.sleep_ms(100)
        else:
            error = "timed out waiting for a connection"
        sta.disconnect()
        return error
    except OSError as exc:
        sta.active(False)
        return str(exc)


def connect_known(known):
    if not known:
        return
    by_ssid = {entry["ssid"]: entry["password"] for entry in known}
    try:
        visible = scan()
    except OSError:
        settings.set_wifi_error("", "could not scan for Wi-Fi networks")
        return
    candidates = [(ssid, bssid) for ssid, (_, bssid, _) in visible if ssid in by_ssid]
    visible_names = {ssid for ssid, _ in candidates}
    # Hidden networks can be joined by name even when the scan has no RSSI.
    candidates.extend((ssid, None) for ssid in by_ssid if ssid not in visible_names)
    for ssid, bssid in candidates:
        error = connect(ssid, by_ssid[ssid], bssid)
        if not error:
            settings.clear_wifi_error()
            print("STA mode:", ssid, sta.ifconfig()[0])
            return
    settings.set_wifi_error(ssid, error)
