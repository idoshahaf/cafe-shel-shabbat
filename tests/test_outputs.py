"""Check the scheduled pulse polarity without hardware."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from device import days


class OutputTests(unittest.TestCase):
    def setUp(self):
        from importlib import import_module

        self.pin = Mock(OUT=1, OPEN_DRAIN=2)
        self.d1, self.d2 = Mock(), Mock()
        self.pin.side_effect = [self.d1, self.d2]
        self.enterContext(patch.dict(sys.modules, machine=SimpleNamespace(Pin=self.pin), days=days))
        self.brew = import_module("device.brew")
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(self.brew, "LAST_RUN", str(Path(tmp) / "last-brew.txt")))
        self.clock = Mock(gmtime=time.gmtime, ticks_add=int.__add__, ticks_diff=int.__sub__)
        self.clock.time.return_value = 1797447540  # Wednesday, 2026-12-16 18:59 UTC
        self.clock.ticks_ms.return_value = 0
        self.enterContext(patch.object(self.brew, "time", self.clock))
        self.scheduler = self.brew.Scheduler()
        self.cfg = dict(output_mode="active_high", espresso_pin="D1", warmup_s=30,
                        tz_offset_min=120, rules=[dict(time="20:59", days=["chol"],
                                                     enabled=True, drink="lungo")])

    def test_active_high_wake_and_lungo(self):
        self.scheduler.poll(self.cfg)
        self.d2.init.assert_not_called()
        self.clock.ticks_ms.return_value = 30000
        self.scheduler.poll(self.cfg)
        for pin in (self.d1, self.d2):
            self.assertEqual(pin.init.call_args_list, [
                call(self.pin.OUT, value=1),
                call(self.pin.OPEN_DRAIN, value=1),
            ])
            pin.value.assert_not_called()
        self.assertEqual(self.clock.sleep_ms.call_args_list, [call(500)] * 2)

    def test_release_on_interrupt(self):
        self.clock.sleep_ms.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.brew.press(self.d1, "active_high")
        self.d1.init.assert_called_with(self.pin.OPEN_DRAIN, value=1)

    def test_open_drain(self):
        self.cfg["output_mode"] = "active_low"
        self.scheduler.poll(self.cfg)
        self.d1.init.assert_not_called()
        self.assertEqual(self.d1.value.call_args_list, [call(0), call(1)])
