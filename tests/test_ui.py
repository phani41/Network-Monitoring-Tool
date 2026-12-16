"""Headless GUI verification tests for NetworkMonitorApp."""

import csv
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from network_monitor.models import CounterReading
from network_monitor.monitor import NetworkMonitorEngine
from network_monitor.ui import NetworkMonitorApp
from tests.test_monitor import FakeClock, FakeNetworkProvider


class TestNetworkMonitorUI(unittest.TestCase):
    root: tk.Tk

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = tk.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.root.destroy()

    def setUp(self) -> None:
        self.window = tk.Toplevel(self.root)
        self.window.withdraw()
        self.provider = FakeNetworkProvider()
        self.clock = FakeClock(100.0)
        self.engine = NetworkMonitorEngine(
            provider=self.provider,
            clock=self.clock,
            interval_seconds=1.0,
        )
        self.app = NetworkMonitorApp(self.window, engine=self.engine, auto_poll=False)
        self.window.update_idletasks()

    def tearDown(self) -> None:
        if not self.app._closing:
            self.app.on_close()

    def test_initial_ui_state_and_interface_metadata(self) -> None:
        self.assertEqual(self.app.status_text_var.get(), "Stopped")
        self.assertEqual(self.app.duration_var.get(), "00:00:00")
        self.assertEqual(str(self.app.export_btn["state"]), "disabled")

        self.app.interface_var.set("eth0")
        self.app._on_interface_selected()
        self.assertEqual(self.app.iface_state_var.get(), "UP")
        self.assertEqual(self.app.iface_speed_var.get(), "1000 Mbps")
        self.assertEqual(self.app.iface_mtu_var.get(), "1500 B")
        self.assertEqual(self.app.iface_ipv4_var.get(), "192.168.1.50")
        self.assertEqual(self.app.iface_mac_var.get(), "AA-BB-CC-DD-EE-01")

    def test_start_sample_updates_reset_export_and_stop(self) -> None:
        self.app.interface_var.set("eth0")
        self.app._on_interface_selected()
        self.app.on_start()

        self.assertTrue(self.engine.is_running)
        self.assertEqual(str(self.app.start_btn["state"]), "disabled")
        self.assertEqual(str(self.app.stop_btn["state"]), "normal")
        self.assertEqual(self.app.status_text_var.get(), "Monitoring")
        self.assertEqual(self.app.sample_count_var.get(), "1")

        # Simulate 1 second elapsed with new traffic
        self.clock.advance(1.0)
        self.provider.counters["eth0"] = CounterReading(
            bytes_sent=126_000,
            bytes_recv=252_000,
            packets_sent=110,
            packets_recv=220,
        )
        self.engine.sample_once()
        self.app.process_pending_events()

        self.assertIn("1.00 Mbps", self.app.upload_speed_var.get())
        self.assertIn("2.00 Mbps", self.app.download_speed_var.get())
        self.assertEqual(self.app.duration_var.get(), "00:00:01")
        self.assertEqual(self.app.sample_count_var.get(), "2")
        self.assertEqual(str(self.app.export_btn["state"]), "normal")
        self.assertEqual(len(self.app.graph._download_points), 2)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "ui_export.csv"
            with patch("network_monitor.ui.filedialog.asksaveasfilename", return_value=str(csv_path)), patch(
                "network_monitor.ui.messagebox.showinfo"
            ) as info_mock:
                self.app.on_export_csv()
            info_mock.assert_called_once()
            self.assertTrue(csv_path.exists())
            with csv_path.open("r", newline="", encoding="utf-8") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(len(rows), 3)

        # Reset while running keeps fresh baseline at sample count 1 and 0 duration
        self.app.on_reset()
        self.assertEqual(self.app.duration_var.get(), "00:00:00")
        self.assertEqual(self.app.sample_count_var.get(), "1")
        self.assertEqual(len(self.app.graph._download_points), 1)

        self.app.on_stop()
        self.assertFalse(self.engine.is_running)
        self.assertEqual(self.app.status_text_var.get(), "Stopped")
        self.assertEqual(str(self.app.start_btn["state"]), "normal")

        # Reset while stopped clears all displayed counters and disables export
        self.app.on_reset()
        self.assertEqual(self.app.sample_count_var.get(), "0")
        self.assertEqual(str(self.app.export_btn["state"]), "disabled")

    def test_disconnected_and_unavailable_status_in_ui(self) -> None:
        self.app.interface_var.set("wlan0")
        self.app._on_interface_selected()
        self.assertEqual(self.app.iface_state_var.get(), "DOWN")

        self.engine.sample_once()
        self.app.process_pending_events()
        self.assertEqual(self.app.status_text_var.get(), "Interface Down (Disconnected)")

        self.provider.counters["wlan0"] = None
        self.clock.advance(1.0)
        self.engine.sample_once()
        self.app.process_pending_events()
        self.assertEqual(self.app.status_text_var.get(), "Interface Unavailable")


if __name__ == "__main__":
    unittest.main()
