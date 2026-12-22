"""Test saved-network changes with a temporary config and no radio."""
import json
import sys
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import Mock, patch

from device import days, http_io


class SavedNetworksTests(unittest.TestCase):
    def setUp(self):
        self.wifi = Mock(connected_ssid="Home")
        self.wifi.ap_has_client.return_value = True
        self.wifi.ap.ifconfig.return_value = ("192.168.4.1",)
        self.enterContext(patch.dict(sys.modules, machine=Mock(), wifi=self.wifi,
                                     days=days, http_io=http_io, brew=Mock(), indicator=Mock()))
        settings = import_module("device.settings")
        sys.modules["settings"] = settings
        self.app = import_module("device.app")
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings.FILE = str(folder / "config.json")
        settings.WIFI_ERR = str(folder / "wifi_error.json")
        self.settings = settings
        self.home = {"ssid": "Home", "password": "secret-home"}
        self.other = {"ssid": "  Café <2> ", "password": "secret-other"}
        self.cfg = dict(settings.load(), wifi=[self.home, self.other], warmup_s=42)
        settings.save(self.cfg)

    def request(self, ssid, method="DELETE"):
        status, _, payload, reboot = self.app.handle(
            method, "/wifi", json.dumps({"ssid": ssid}), "192.168.4.2", cfg=self.cfg)
        self.assertNotIn("secret-", payload)
        return int(status[:3]), json.loads(payload), reboot

    def test_inactive_forget_is_persistent_and_preserves_the_rest(self):
        self.settings.set_wifi_error(self.other["ssid"], "failed")
        self.assertEqual(self.request(self.other["ssid"]),
                         (200, {"known": ["Home"], "restart": False}, False))
        self.assertEqual(self.cfg["wifi"], [self.home])
        self.assertEqual(self.settings.load(), self.cfg)
        self.assertEqual(self.cfg["warmup_s"], 42)
        self.assertIsNone(self.settings.get_wifi_error())
        self.wifi.connect.assert_not_called()
        self.wifi.sta.disconnect.assert_not_called()

    def test_active_forget_restarts_with_remaining_networks(self):
        status, result, reboot = self.request("Home")
        self.assertEqual(status, 200)
        self.assertTrue(reboot and result["restart"])
        self.assertEqual(self.settings.load()["wifi"], [self.other])

    def test_last_network_can_be_forgotten(self):
        self.request(self.other["ssid"])
        self.assertEqual(self.request("Home"), (200, {"known": [], "restart": True}, True))
        self.assertEqual(self.settings.load()["wifi"], [])

    def test_requires_setup_ap(self):
        self.wifi.ap_has_client.return_value = False
        for method in ("DELETE", "POST"):
            self.assertEqual(self.request("Home", method)[0], 409)
        self.assertEqual(self.settings.load()["wifi"], [self.home, self.other])
        self.wifi.connect.assert_not_called()

    def test_invalid_unknown_and_failed_write_leave_credentials_alone(self):
        for invalid in ("", None, [], "é" * 17, "a\x00b"):
            self.assertEqual(self.request(invalid)[0], 400)
        self.assertEqual(self.request("home")[0], 404)
        with patch.object(self.settings, "save", side_effect=OSError("full")):
            status, _, reboot = self.request("Home")
            self.assertEqual(status, 500)
            self.assertFalse(reboot)
        self.assertEqual(self.cfg["wifi"], [self.home, self.other])
        self.assertEqual(self.settings.load(), self.cfg)

    def test_save_still_tests_and_reuses_saved_password(self):
        self.wifi.connect.return_value = None
        self.assertEqual(self.request("Home", "POST"), (200, {"ok": True}, True))
        self.wifi.connect.assert_called_once_with("Home", "secret-home")


class SetupAccessPointTests(unittest.TestCase):
    def setUp(self):
        network = Mock()
        self.sta, self.ap = Mock(), Mock()
        network.WLAN.side_effect = [self.sta, self.ap]
        self.enterContext(patch.dict(sys.modules, network=network, settings=Mock()))
        self.wifi = import_module("device.wifi")
        self.now = 0
        self.wifi.time = Mock(ticks_ms=lambda: self.now, ticks_diff=lambda a, b: a - b,
                              ticks_add=lambda a, b: a + b)
        self.ap.active.return_value = False
        self.wifi.start_ap = Mock()

    def test_joined_network_keeps_multicast_until_setup_is_needed(self):
        self.sta.isconnected.return_value = True
        self.wifi.poll_ap()
        self.wifi.start_ap.assert_not_called()
        self.sta.isconnected.return_value = False
        self.now += 1000
        self.wifi.poll_ap()
        self.wifi.start_ap.assert_called_once_with()

    def test_offline_boot_starts_setup_and_retries_on_failure(self):
        self.sta.isconnected.return_value = False
        self.wifi.start_ap.side_effect = [OSError("busy"), None]
        with patch("builtins.print"):
            self.wifi.poll_ap()
        self.wifi.start_ap.assert_called_once_with()
        self.now += 20000
        self.wifi.poll_ap()
        self.assertEqual(self.wifi.start_ap.call_count, 2)

    def test_setup_closes_only_after_last_client_leaves_and_station_is_online(self):
        self.ap.active.return_value = True
        self.wifi.portal_dns = dns = Mock()
        self.ap.status.return_value = [(b"mac", "192.168.4.2")]
        self.wifi.poll_ap()
        self.ap.status.return_value = []
        self.now += self.wifi.AP_WINDOW_MS - 1000
        self.wifi.poll_ap()
        self.sta.isconnected.return_value = False
        self.now += 1000
        self.wifi.poll_ap()
        self.ap.active.assert_any_call()
        dns.close.assert_not_called()
        self.sta.isconnected.return_value = True
        self.now += 1000
        self.wifi.poll_ap()
        self.ap.active.assert_called_with(False)
        dns.close.assert_called_once_with()
        self.assertIsNone(self.wifi.portal_dns)
