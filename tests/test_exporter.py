"""Unit tests for CSV statistics export."""

import csv
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from network_monitor.exporter import CSV_HEADERS, export_samples_to_csv
from network_monitor.models import TrafficSample


class TestExporter(unittest.TestCase):
    def _sample(self) -> TrafficSample:
        return TrafficSample(
            timestamp=datetime(2026, 12, 16, 15, 35, 10),
            elapsed_seconds=5.0,
            interface_name="eth0",
            interface_up=True,
            interface_available=True,
            upload_bps=125_000.0,
            download_bps=250_000.0,
            upload_mbps=1.0,
            download_mbps=2.0,
            packets_sent_per_sec=100.0,
            packets_recv_per_sec=200.0,
            session_bytes_sent=500_000,
            session_bytes_recv=1_000_000,
            session_packets_sent=400,
            session_packets_recv=800,
            total_bytes_sent=10_000_000,
            total_bytes_recv=20_000_000,
            total_packets_sent=5_000,
            total_packets_recv=9_000,
            errin=1,
            errout=0,
            dropin=2,
            dropout=0,
            peak_upload_bps=125_000.0,
            peak_download_bps=250_000.0,
            status_message="Monitoring",
        )

    def test_export_writes_headers_and_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "nested" / "stats.csv"
            count = export_samples_to_csv([self._sample()], out_path)
            self.assertEqual(count, 1)
            self.assertTrue(out_path.exists())

            with out_path.open("r", newline="", encoding="utf-8") as handle:
                rows = list(csv.reader(handle))

            self.assertEqual(rows[0], CSV_HEADERS)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1][0], "2026-12-16T15:35:10")
            self.assertEqual(rows[1][2], "eth0")
            self.assertEqual(rows[1][6], "125000.00")
            self.assertEqual(rows[1][7], "250000.00")
            self.assertEqual(rows[1][8], "1.0000")
            self.assertEqual(rows[1][9], "2.0000")

    def test_export_empty_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "empty.csv"
            with self.assertRaises(ValueError):
                export_samples_to_csv([], out_path)


if __name__ == "__main__":
    unittest.main()
