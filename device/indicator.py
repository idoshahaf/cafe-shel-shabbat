"""One status LED, including during Wi-Fi scans and NTP startup."""
import time
import machine
from machine import Pin, Timer

# (GPIO, lit level). None selects WS2812 data. D1/D2 are brew outputs.
PINS = {"onboard": (2, 0), "D3": (0, 0), "D5": (14, 1), "D6": (12, 1), "D7": (13, 1)}
if hasattr(machine, "bitstream"):
    PINS.update({"WS2812-D5": (14, None), "WS2812-D6": (12, None), "WS2812-D7": (13, None)})

READY = 0
STARTING = 1
BLOCKED = 2
CLOCK_ERROR = 3
BREWING = 4

_selected = "off"
_state = READY
_pin = None
_timer = None
_level = 0
_frame = bytearray(3)


def _pixel(brightness):
    # One GRB pixel, using MicroPython's 800 kHz NeoPixel timings in ns.
    # Reuse the frame to avoid allocating on each timer callback.
    _frame[0] = 0 if _state in (BLOCKED, CLOCK_ERROR) else brightness
    _frame[1] = 0 if _state in (READY, BREWING) else brightness
    machine.bitstream(_pin, 0, (400, 850, 800, 450), _frame)


def _fade(timer):
    global _level
    if timer is _timer:
        # Square the ramp for a more even perceived fade. Only the midpoint
        # is completely dark, even at the low end of the 8-bit range.
        _level = (_level + 1) % 100
        distance = abs(_level - 50)
        _pixel((distance * distance * 255 + 2499) // 2500)


def _toggle(timer):
    global _level
    if timer is _timer and _pin is not None:
        _level ^= 1
        _pin.value(_level)


def show(selected, state):
    global _pin, _timer, _level, _selected, _state
    if not isinstance(selected, str) or selected not in PINS:
        selected = "off"
    if selected == _selected and state == _state:
        return
    if _timer is not None:
        old, _timer = _timer, None
        old.deinit()
    if _pin is not None and selected != _selected:
        lit = PINS[_selected][1]
        if lit is None:
            time.sleep_us(350)  # Allow the last frame to latch before clearing.
            _pixel(0)
            time.sleep_us(350)  # Keep DIN low until the off frame latches.
        else:
            _pin.value(1 - lit)
        _pin.init(Pin.IN)
        _pin = None
    _selected, _state = selected, state
    if selected == "off":
        return
    gpio, lit = PINS[selected]
    if lit is None:
        _pin = Pin(gpio, Pin.OUT, value=0)
        time.sleep_us(350)
        _level = 0
        _pixel(255)
        if state in (READY, BLOCKED):
            return
        period, callback = 20, _fade
    else:
        _level = lit
        _pin = Pin(gpio, Pin.OPEN_DRAIN if selected == "D3" else Pin.OUT, value=lit)
        if state in (READY, BREWING):
            return
        period = 500 if state == STARTING else 125
        callback = _toggle
    _timer = Timer(-1)
    _timer.init(period=period, mode=Timer.PERIODIC, callback=callback)


def failed():
    show(_selected, BLOCKED)
