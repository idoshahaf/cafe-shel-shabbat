"""Status patterns and scheduler health without touching the board."""
import json
import runpy
import sys
import tempfile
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
        for target in ("D1", "D2", "D4", 5, None, [], "unknown"):
            with self.assertRaises(ValueError):
                self.app.apply(self.cfg, {"status_led": target})
        for target in ("off", "onboard", "D3", "D5", "D6", "D7"):
            self.app.apply(self.cfg, {"status_led": target})
            self.settings.save(self.cfg)
            self.assertEqual(self.settings.load()["status_led"], target)
        for enabled, expected in ((True, "onboard"), (False, "off")):
            Path(self.settings.FILE).write_text(json.dumps({"led_enabled": enabled}))
            self.assertEqual(self.settings.load()["status_led"], expected)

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
