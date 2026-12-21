"""Status patterns and scheduler health without touching the board."""
import json
import runpy
import sys
import tempfile
import time
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import Mock, patch

DEVICE = Path(__file__).resolve().parents[1] / "device"


class IndicatorTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, "path", [str(DEVICE)] + sys.path))
        self.machine = Mock()
        self.machine.Pin.side_effect = lambda *a, **kw: Mock()
        self.machine.Timer.side_effect = lambda *a: Mock()
        self.wifi = Mock()
        self.wifi.sta.isconnected.return_value = False
        self.wifi.ap.active.return_value = False
        self.enterContext(patch.dict(sys.modules, machine=self.machine, wifi=self.wifi))
        self.led = import_module("indicator")
        self.enterContext(patch.object(self.led, "time"))
        self.frames = []
        self.machine.bitstream.side_effect = lambda pin, mode, timings, data: self.frames.append(bytes(data))
        self.app = import_module("app")
        self.settings = self.app.settings
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings.FILE = str(root / "config.json")
        self.app.brew.LAST_RUN = str(root / "last-brew.txt")
        self.cfg = self.settings.load()

    def test_boot_blinks_before_wifi_then_ready_then_blocked(self):
        def check_startup(known):
            self.assertEqual(self.led._timer.init.call_args.kwargs["period"], 500)
            self.machine.Pin.assert_called_with(2, self.machine.Pin.OUT, value=0)
        self.wifi.connect_known.side_effect = check_startup
        runpy.run_path(str(DEVICE / "boot.py"))
        self.wifi.connect_known.assert_called_once()
        startup = self.led._timer
        startup.init.call_args.kwargs["callback"](startup)
        self.led._pin.value.assert_called_with(1)
        self.led.show("onboard", self.led.READY)
        startup.deinit.assert_called_once()
        self.machine.Pin.assert_called_with(2, self.machine.Pin.OUT, value=0)
        self.assertIsNone(self.led._timer)
        self.led.failed()
        fast = self.led._timer
        self.assertEqual(fast.init.call_args.kwargs["period"], 125)
        self.led.show("onboard", self.led.BLOCKED)
        self.assertIs(self.led._timer, fast)
        self.led.show("off", self.led.READY)
        fast.deinit.assert_called_once()
        self.assertIsNone(self.led._pin)

    def test_switching_pins_and_stale_timer(self):
        self.led.show("D3", self.led.BLOCKED)
        self.machine.Pin.assert_called_with(0, self.machine.Pin.OPEN_DRAIN, value=0)
        pin, timer = self.led._pin, self.led._timer
        self.led.show("D5", self.led.READY)
        pin.value.assert_called_with(1)
        pin.init.assert_called_with(self.machine.Pin.IN)
        self.machine.Pin.assert_called_with(14, self.machine.Pin.OUT, value=1)
        self.led._toggle(timer)
        self.led._pin.value.assert_not_called()

    def test_validation_and_saved_choice(self):
        for target in ("D1", "D2", "D4", "WS2812-D1", "WS2812-D2", "WS2812-D3", 5, None, [], "unknown"):
            with self.assertRaises(ValueError):
                self.app.apply(self.cfg, {"status_led": target})
        for target in ("off", "onboard", "D3", "D5", "D6", "D7", "WS2812-D5", "WS2812-D6", "WS2812-D7"):
            self.app.apply(self.cfg, {"status_led": target})
            self.settings.save(self.cfg)
            self.assertEqual(self.settings.load()["status_led"], target)
        for enabled, expected in ((True, "onboard"), (False, "off")):
            Path(self.settings.FILE).write_text(json.dumps({"led_enabled": enabled}))
            self.assertEqual(self.settings.load()["status_led"], expected)

    def tick(self, count):
        timer = self.led._timer
        callback = timer.init.call_args.kwargs["callback"]
        for _ in range(count):
            callback(timer)

    def test_pixel_startup_and_switching(self):
        self.cfg["status_led"] = "WS2812-D5"
        self.settings.save(self.cfg)
        def check_startup(known):
            self.machine.Pin.assert_called_with(14, self.machine.Pin.OUT, value=0)
            self.assertEqual(self.frames, [bytes([255, 255, 0])])
            self.tick(100)
        self.wifi.connect_known.side_effect = check_startup
        runpy.run_path(str(DEVICE / "boot.py"))
        self.wifi.connect_known.assert_called_once()
        self.assertEqual(self.frames[50], bytes(3))
        self.assertEqual(self.frames.count(bytes(3)), 1)
        self.assertEqual(self.led._timer.init.call_args.kwargs["period"], 20)
        self.assertEqual(self.frames, self.frames[::-1])
        self.assertEqual(self.frames[:51], sorted(self.frames[:51], reverse=True))
        self.assertGreater(len(set(self.frames)), 40)
        self.assertTrue(all(g == r and b == 0 for g, r, b in self.frames))
        timer = self.led._timer
        self.led.show("WS2812-D6", self.led.READY)
        self.machine.Pin.assert_called_with(12, self.machine.Pin.OUT, value=0)
        self.assertEqual(self.frames[-2:], [bytes(3), bytes([255, 0, 0])])  # GRB
        timer.deinit.assert_called_once()
        self.assertIsNone(self.led._timer)
        self.led.show("off", self.led.READY)
        self.assertEqual(self.frames[-1], bytes(3))
        count = len(self.frames)
        timer.init.call_args.kwargs["callback"](timer)
        self.assertEqual(len(self.frames), count)

    def test_unset_clock_and_other_faults(self):
        self.cfg["status_led"] = "WS2812-D7"
        scheduler = self.app.brew.Scheduler()
        with patch.object(self.app, "clock_set", return_value=False):
            self.app.poll_scheduler(self.cfg, scheduler)
            self.machine.Pin.assert_called_with(13, self.machine.Pin.OUT, value=0)
            self.assertEqual(self.frames[-1], bytes([0, 255, 0]))
            self.tick(50)
            self.assertEqual(self.frames[-1], bytes(3))
            self.tick(50)
            self.assertEqual(self.frames[-1], bytes([0, 255, 0]))
        self.app.poll_scheduler(self.cfg, scheduler)
        self.assertEqual(self.frames[-1], bytes([255, 0, 0]))
        self.assertIsNone(self.led._timer)
        scheduler.last_run = None
        self.app.poll_scheduler(self.cfg, scheduler)
        self.assertEqual(self.frames[-1], bytes([0, 255, 0]))
        self.assertIsNone(self.led._timer)
        self.led.show("WS2812-D7", self.led.BREWING)
        self.led.failed()
        self.assertEqual(self.frames[-1], bytes([0, 255, 0]))
        self.assertIsNone(self.led._timer)

    def start_cycle(self):
        clock = Mock(gmtime=time.gmtime, localtime=time.localtime,
                     ticks_add=int.__add__, ticks_diff=int.__sub__)
        clock.time.return_value = 1797447540  # Wednesday 18:59 UTC
        clock.ticks_ms.return_value = 0
        self.enterContext(patch.object(self.app.brew, "time", clock))
        self.enterContext(patch.object(self.app, "time", clock))
        self.cfg.update(status_led="WS2812-D5", rules=[
            dict(time="18:59", enabled=True, days=["chol"], drink="lungo")])
        scheduler = self.app.brew.Scheduler()
        self.press_timers = []
        def edge(value):
            self.assertIsNotNone(self.led._timer)
            self.press_timers.append(self.led._timer)
        scheduler.d1.value.side_effect = scheduler.d2.value.side_effect = edge
        clock.sleep_ms.side_effect = lambda ms: self.tick(ms // 20)
        self.app.poll_scheduler(self.cfg, scheduler)
        return scheduler, clock

    def test_same_green_fade_through_both_presses(self):
        scheduler, clock = self.start_cycle()
        timer = self.led._timer
        self.assertEqual(self.press_timers, [timer] * 2)
        self.assertTrue(0 < self.frames[-1][0] < 255)
        self.app.poll_scheduler(self.cfg, scheduler)
        self.tick(25)
        self.assertEqual(self.frames[-1], bytes(3))
        clock.ticks_ms.return_value = 30000
        self.app.poll_scheduler(self.cfg, scheduler)
        self.assertEqual(self.press_timers, [timer] * 4)
        self.assertTrue(all(r == b == 0 for g, r, b in self.frames))
        self.assertEqual(self.frames[-1], bytes([255, 0, 0]))
        self.assertIsNone(self.led._timer)

    def test_cancel_warmup_returns_to_ready(self):
        scheduler, _ = self.start_cycle()
        self.cfg["rules"] = []
        self.app.poll_scheduler(self.cfg, scheduler)
        self.assertIsNone(self.led._timer)
        self.assertEqual(self.frames[-1], bytes([255, 0, 0]))
        scheduler.d2.value.assert_not_called()

    def test_blockers_and_recovery_even_without_wifi(self):
        scheduler = self.app.brew.Scheduler()
        def reason():
            return self.app.blocker(self.cfg, scheduler)
        self.assertIsNone(reason())
        with patch.object(self.app, "clock_set", return_value=False):
            self.assertIn("clock", reason())
        scheduler.last_run = None
        self.assertIn("read", reason())
        scheduler.last_run = self.app.time.time() // 60 + 10
        self.assertIn("behind", reason())
        scheduler.last_run = -1
        scheduler.write_failed = True
        self.assertIn("save", reason())
        scheduler.poll(self.cfg)
        self.assertIsNone(reason())
        Path(self.settings.FILE).write_text("{")
        self.settings.load()
        self.assertIn("settings", reason())
        self.settings.save(self.cfg)
        self.assertIsNone(reason())
