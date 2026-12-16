"""Unit tests for unit-scaling and duration formatting helpers."""

import unittest

from network_monitor.formatting import (
    bytes_per_sec_to_mbps,
    format_bytes,
    format_duration,
    format_mbps,
    format_packet_rate,
    format_speed,
)


class TestFormatting(unittest.TestCase):
    def test_format_bytes_scales_units(self) -> None:
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(-25), "0 B")
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1024), "1.00 KB")
        self.assertEqual(format_bytes(1536), "1.50 KB")
        self.assertEqual(format_bytes(5 * 1024 * 1024), "5.00 MB")
        self.assertEqual(format_bytes(2 * 1024**3), "2.00 GB")

    def test_format_speed_scales_units(self) -> None:
        self.assertEqual(format_speed(0), "0 B/s")
        self.assertEqual(format_speed(750), "750 B/s")
        self.assertEqual(format_speed(1536), "1.50 KB/s")
        self.assertEqual(format_speed(150 * 1024), "150.0 KB/s")
        self.assertEqual(format_speed(2.5 * 1024 * 1024), "2.50 MB/s")

    def test_bytes_per_sec_to_mbps(self) -> None:
        self.assertAlmostEqual(bytes_per_sec_to_mbps(125_000), 1.0)
        self.assertAlmostEqual(bytes_per_sec_to_mbps(1_250_000), 10.0)
        self.assertEqual(bytes_per_sec_to_mbps(-100), 0.0)

    def test_format_mbps_and_packet_rate(self) -> None:
        self.assertEqual(format_mbps(12.345), "12.35 Mbps")
        self.assertEqual(format_mbps(-1), "0.00 Mbps")
        self.assertEqual(format_packet_rate(42.5), "42.5 pkt/s")
        self.assertEqual(format_packet_rate(1250.4), "1,250 pkt/s")

    def test_format_duration(self) -> None:
        self.assertEqual(format_duration(0), "00:00:00")
        self.assertEqual(format_duration(-5), "00:00:00")
        self.assertEqual(format_duration(65), "00:01:05")
        self.assertEqual(format_duration(3661), "01:01:01")


if __name__ == "__main__":
    unittest.main()
