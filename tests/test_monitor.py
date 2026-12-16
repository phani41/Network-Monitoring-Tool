"""Unit and integration tests for NetworkMonitorEngine and PsutilNetworkProvider."""

from datetime import datetime
import time
from typing import Dict, List, Optional, Tuple
import unittest

from network_monitor.models import CounterReading, InterfaceInfo
from network_monitor.monitor import ALL_INTERFACES, NetworkMonitorEngine, PsutilNetworkProvider


class FakeNetworkProvider:
    """Deterministic in-memory network provider for unit tests."""

    def __init__(self) -> None:
        self.interfaces: List[str] = [ALL_INTERFACES, "eth0", "wlan0"]
        self.infos: Dict[str, InterfaceInfo] = {
            ALL_INTERFACES: InterfaceInfo(
                name=ALL_INTERFACES,
                is_up=True,
                speed_mbps=None,
                mtu=None,
                ipv4_address=None,
                mac_address=None,
                is_available=True,
            ),
            "eth0": InterfaceInfo(
                name="eth0",
                is_up=True,
                speed_mbps=1000,
                mtu=1500,
                ipv4_address="192.168.1.50",
                mac_address="AA-BB-CC-DD-EE-01",
                is_available=True,
            ),
            "wlan0": InterfaceInfo(
                name="wlan0",
                is_up=False,
                speed_mbps=None,
                mtu=1500,
                ipv4_address=None,
                mac_address="AA-BB-CC-DD-EE-02",
                is_available=True,
            ),
        }
        self.counters: Dict[str, Optional[CounterReading]] = {
            ALL_INTERFACES: CounterReading(1000, 2000, 10, 20),
            "eth0": CounterReading(1000, 2000, 10, 20),
            "wlan0": CounterReading(500, 500, 5, 5),
        }

    def list_interfaces(self) -> List[str]:
        return list(self.interfaces)

    def get_interface_info(self, interface_name: str) -> InterfaceInfo:
        return self.infos.get(
            interface_name,
            InterfaceInfo(
                name=interface_name,
                is_up=None,
                speed_mbps=None,
                mtu=None,
                ipv4_address=None,
                mac_address=None,
                is_available=False,
            ),
        )

    def read_counters(self, interface_name: str) -> Optional[CounterReading]:
        return self.counters.get(interface_name)


class FakeClock:
    """Controllable monotonic clock for deterministic rate tests."""

    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestNetworkMonitorEngine(unittest.TestCase):
    def test_counter_delta_bandwidth_calculation(self) -> None:
        provider = FakeNetworkProvider()
        clock = FakeClock(100.0)
        engine = NetworkMonitorEngine(
            provider=provider,
            clock=clock,
            now_fn=lambda: datetime(2026, 12, 16, 15, 30, 0),
        )

        baseline = engine.sample_once()
        self.assertEqual(baseline.upload_bps, 0.0)
        self.assertEqual(baseline.download_bps, 0.0)
        self.assertEqual(baseline.session_bytes_sent, 0)

        # Advance 2 seconds: +250,000 B sent (125 KB/s = 1.0 Mbps), +500,000 B recv (250 KB/s = 2.0 Mbps)
        clock.advance(2.0)
        provider.counters[ALL_INTERFACES] = CounterReading(
            bytes_sent=251_000,
            bytes_recv=502_000,
            packets_sent=110,
            packets_recv=220,
        )
        sample = engine.sample_once()

        self.assertAlmostEqual(sample.upload_bps, 125_000.0)
        self.assertAlmostEqual(sample.download_bps, 250_000.0)
        self.assertAlmostEqual(sample.upload_mbps, 1.0)
        self.assertAlmostEqual(sample.download_mbps, 2.0)
        self.assertAlmostEqual(sample.packets_sent_per_sec, 50.0)
        self.assertAlmostEqual(sample.packets_recv_per_sec, 100.0)
        self.assertEqual(sample.session_bytes_sent, 250_000)
        self.assertEqual(sample.session_bytes_recv, 500_000)
        self.assertEqual(sample.session_packets_sent, 100)
        self.assertEqual(sample.session_packets_recv, 200)

    def test_counter_reset_clamps_negative_deltas(self) -> None:
        provider = FakeNetworkProvider()
        clock = FakeClock(10.0)
        logs: List[Tuple[str, str]] = []
        engine = NetworkMonitorEngine(
            provider=provider,
            clock=clock,
            on_log=lambda lvl, msg: logs.append((lvl, msg)),
        )

        engine.sample_once()
        clock.advance(1.0)
        provider.counters[ALL_INTERFACES] = CounterReading(100, 200, 1, 2)
        sample = engine.sample_once()

        self.assertEqual(sample.upload_bps, 0.0)
        self.assertEqual(sample.download_bps, 0.0)
        self.assertEqual(sample.session_bytes_sent, 0)
        self.assertTrue(any("counter reset" in msg.lower() for _, msg in logs))

    def test_disconnected_and_unavailable_interface_handling(self) -> None:
        provider = FakeNetworkProvider()
        clock = FakeClock(50.0)
        logs: List[Tuple[str, str]] = []
        engine = NetworkMonitorEngine(
            provider=provider,
            clock=clock,
            on_log=lambda lvl, msg: logs.append((lvl, msg)),
        )

        engine.set_interface("wlan0")
        down_sample = engine.sample_once()
        self.assertFalse(down_sample.interface_up)
        self.assertTrue(down_sample.interface_available)
        self.assertEqual(down_sample.status_message, "Interface Down (Disconnected)")

        # Simulate adapter removal / disappearance
        provider.counters["wlan0"] = None
        clock.advance(1.0)
        missing_sample = engine.sample_once()
        self.assertFalse(missing_sample.interface_available)
        self.assertEqual(missing_sample.status_message, "Interface Unavailable")
        self.assertEqual(missing_sample.upload_bps, 0.0)

        # Simulate adapter returning with higher baseline counters: should re-baseline to 0 delta
        provider.counters["wlan0"] = CounterReading(999_999, 999_999, 500, 500)
        provider.infos["wlan0"] = InterfaceInfo(
            name="wlan0",
            is_up=True,
            speed_mbps=300,
            mtu=1500,
            ipv4_address="192.168.1.90",
            mac_address="AA-BB-CC-DD-EE-02",
            is_available=True,
        )
        clock.advance(1.0)
        reconnected = engine.sample_once()
        self.assertTrue(reconnected.interface_available)
        self.assertEqual(reconnected.upload_bps, 0.0)
        self.assertEqual(reconnected.download_bps, 0.0)
        self.assertEqual(reconnected.status_message, "Monitoring")

    def test_interface_switch_and_reset_statistics(self) -> None:
        provider = FakeNetworkProvider()
        clock = FakeClock(10.0)
        engine = NetworkMonitorEngine(provider=provider, clock=clock)

        engine.sample_once()
        clock.advance(1.0)
        provider.counters[ALL_INTERFACES] = CounterReading(11_000, 22_000, 20, 40)
        engine.sample_once()
        self.assertEqual(len(engine.get_history()), 2)

        engine.set_interface("eth0")
        self.assertEqual(engine.selected_interface, "eth0")
        self.assertEqual(len(engine.get_history()), 0)

        engine.sample_once()
        clock.advance(1.0)
        provider.counters["eth0"] = CounterReading(6_000, 12_000, 30, 60)
        sample = engine.sample_once()
        self.assertEqual(sample.session_bytes_sent, 5_000)

        engine.reset_statistics()
        self.assertEqual(len(engine.get_history()), 0)
        self.assertEqual(engine.get_elapsed_seconds(), 0.0)

    def test_threaded_start_and_graceful_stop(self) -> None:
        provider = FakeNetworkProvider()
        samples = []
        engine = NetworkMonitorEngine(
            provider=provider,
            on_sample=samples.append,
            interval_seconds=0.08,
        )

        self.assertTrue(engine.start())
        self.assertFalse(engine.start())  # duplicate start ignored
        time.sleep(0.22)
        self.assertTrue(engine.stop(timeout=1.0))
        self.assertFalse(engine.is_running)
        self.assertGreaterEqual(len(samples), 2)

    def test_live_psutil_provider_smoke(self) -> None:
        provider = PsutilNetworkProvider()
        interfaces = provider.list_interfaces()
        self.assertIn(ALL_INTERFACES, interfaces)
        info = provider.get_interface_info(ALL_INTERFACES)
        self.assertEqual(info.name, ALL_INTERFACES)
        counters = provider.read_counters(ALL_INTERFACES)
        if counters is not None:
            self.assertGreaterEqual(counters.bytes_sent, 0)
            self.assertGreaterEqual(counters.bytes_recv, 0)


if __name__ == "__main__":
    unittest.main()
