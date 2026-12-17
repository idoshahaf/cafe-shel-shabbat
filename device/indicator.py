"""One status LED, including during Wi-Fi scans and NTP startup."""
from machine import Pin, Timer

# (GPIO, lit level). GPIO0 (D3) must be high at boot. D1/D2 are brew outputs.
PINS = {"onboard": (2, 0), "D3": (0, 0), "D5": (14, 1), "D6": (12, 1), "D7": (13, 1)}
STARTING = 500
BLOCKED = 125
READY = 0

_selected = "off"
_period = READY
_pin = None
_timer = None
_level = 0


def _toggle(timer):
    global _level
    if timer is _timer and _pin is not None:
        _level ^= 1
        _pin.value(_level)


def show(selected, period):
    global _pin, _timer, _level, _selected, _period
    if selected == _selected and period == _period:
        return
    if not isinstance(selected, str) or selected not in PINS:
        selected = "off"
    if _timer is not None:
        old, _timer = _timer, None
        old.deinit()
    if _pin is not None and selected != _selected:
        _pin.value(1 - PINS[_selected][1])
        _pin.init(Pin.IN)
        _pin = None
    _selected, _period = selected, period
    if selected == "off":
        return
    gpio, _level = PINS[selected]
    _pin = Pin(gpio, Pin.OPEN_DRAIN if selected == "D3" else Pin.OUT, value=_level)
    if period:
        _timer = Timer(-1)
        _timer.init(period=period, mode=Timer.PERIODIC, callback=_toggle)


def failed():
    show(_selected, BLOCKED)
