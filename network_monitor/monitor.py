"""Core network counter polling engine and psutil interface abstraction."""

from collections import deque
from datetime import datetime
import logging
import socket
import threading
import time
from typing import Callable, Deque, List, Optional, Protocol, Tuple

import psutil

from network_monitor.formatting import bytes_per_sec_to_mbps
from network_monitor.models import CounterReading, InterfaceInfo, TrafficSample

logger = logging.getLogger(__name__)

ALL_INTERFACES = "All Interfaces"


class NetworkProvider(Protocol):
    """Protocol abstracting OS network interface discovery and counter reads."""

    def list_interfaces(self) -> List[str]:
        """Return available interface choices including the aggregate option."""

    def get_interface_info(self, interface_name: str) -> InterfaceInfo:
        """Return metadata for the given interface name."""

    def read_counters(self, interface_name: str) -> Optional[CounterReading]:
        """Return current raw I/O counters for the interface, or None if unavailable."""


class PsutilNetworkProvider:
    """psutil-backed implementation reading OS-level network interface counters."""

    def list_interfaces(self) -> List[str]:
        """Return [ALL_INTERFACES] followed by sorted discovered interface names."""
        names = set()
        try:
            pernic = psutil.net_io_counters(pernic=True) or {}
            names.update(pernic.keys())
        except (psutil.Error, OSError) as exc:
            logger.warning("Failed to list per-NIC I/O counters: %s", exc)

        try:
            stats = psutil.net_if_stats() or {}
            names.update(stats.keys())
        except (psutil.Error, OSError) as exc:
            logger.warning("Failed to list interface status entries: %s", exc)

        return [ALL_INTERFACES] + sorted(names)

    def get_interface_info(self, interface_name: str) -> InterfaceInfo:
        """Collect interface operational state, speed, MTU, IPv4, and MAC address."""
        if interface_name == ALL_INTERFACES:
            return self._get_aggregate_info()

        nic_stat = None
        is_available = False
        ipv4_addr: Optional[str] = None
        mac_addr: Optional[str] = None

        try:
            pernic = psutil.net_io_counters(pernic=True) or {}
            is_available = interface_name in pernic
        except (psutil.Error, OSError) as exc:
            logger.warning("Unable to query per-NIC counters for '%s': %s", interface_name, exc)

        try:
            stats = psutil.net_if_stats() or {}
            nic_stat = stats.get(interface_name)
        except (psutil.Error, OSError) as exc:
            logger.warning("Unable to query NIC stats for '%s': %s", interface_name, exc)

        try:
            addrs = (psutil.net_if_addrs() or {}).get(interface_name, [])
            ipv4_addr, mac_addr = self._extract_addresses(addrs)
        except (psutil.Error, OSError) as exc:
            logger.warning("Unable to query NIC addresses for '%s': %s", interface_name, exc)

        speed = nic_stat.speed if nic_stat is not None and nic_stat.speed > 0 else None
        mtu = nic_stat.mtu if nic_stat is not None and nic_stat.mtu > 0 else None
        is_up = nic_stat.isup if nic_stat is not None else None

        return InterfaceInfo(
            name=interface_name,
            is_up=is_up,
            speed_mbps=speed,
            mtu=mtu,
            ipv4_address=ipv4_addr,
            mac_address=mac_addr,
            is_available=is_available,
        )

    def read_counters(self, interface_name: str) -> Optional[CounterReading]:
        """Read current OS network counters for either all interfaces or one NIC."""
        try:
            if interface_name == ALL_INTERFACES:
                raw = psutil.net_io_counters(pernic=False)
            else:
                pernic = psutil.net_io_counters(pernic=True) or {}
                raw = pernic.get(interface_name)
        except (psutil.Error, OSError) as exc:
            logger.warning("Failed reading counters for '%s': %s", interface_name, exc)
            return None

        if raw is None:
            return None

        return CounterReading(
            bytes_sent=int(raw.bytes_sent or 0),
            bytes_recv=int(raw.bytes_recv or 0),
            packets_sent=int(raw.packets_sent or 0),
            packets_recv=int(raw.packets_recv or 0),
            errin=int(getattr(raw, "errin", 0) or 0),
            errout=int(getattr(raw, "errout", 0) or 0),
            dropin=int(getattr(raw, "dropin", 0) or 0),
            dropout=int(getattr(raw, "dropout", 0) or 0),
        )

    def _get_aggregate_info(self) -> InterfaceInfo:
        """Build summary metadata for the aggregate 'All Interfaces' selection."""
        is_up: Optional[bool] = None
        is_available = False
        try:
            stats = psutil.net_if_stats() or {}
            if stats:
                is_up = any(entry.isup for entry in stats.values())
        except (psutil.Error, OSError) as exc:
            logger.warning("Unable to inspect aggregate interface states: %s", exc)

        try:
            is_available = psutil.net_io_counters(pernic=False) is not None
        except (psutil.Error, OSError) as exc:
            logger.warning("Unable to inspect global I/O counters: %s", exc)

        return InterfaceInfo(
            name=ALL_INTERFACES,
            is_up=is_up,
            speed_mbps=None,
            mtu=None,
            ipv4_address=None,
            mac_address=None,
            is_available=is_available,
        )

    @staticmethod
    def _extract_addresses(addrs: list) -> Tuple[Optional[str], Optional[str]]:
        """Extract first IPv4 address and link-layer MAC address from psutil entries."""
        ipv4_addr: Optional[str] = None
        mac_addr: Optional[str] = None
        link_family = getattr(psutil, "AF_LINK", None)

        for entry in addrs:
            if entry.family == socket.AF_INET and entry.address and ipv4_addr is None:
                ipv4_addr = entry.address
            elif link_family is not None and entry.family == link_family and entry.address and mac_addr is None:
                mac_addr = entry.address

        return ipv4_addr, mac_addr


class NetworkMonitorEngine:
    """Thread-safe polling engine computing bandwidth and packet rates from OS counters."""

    def __init__(
        self,
        provider: Optional[NetworkProvider] = None,
        on_sample: Optional[Callable[[TrafficSample], None]] = None,
        on_log: Optional[Callable[[str, str], None]] = None,
        on_state_change: Optional[Callable[[bool], None]] = None,
        interval_seconds: float = 1.0,
        max_history: int = 86400,
        clock: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] = datetime.now,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        if max_history <= 0:
            raise ValueError("max_history must be positive")

        self._provider: NetworkProvider = provider or PsutilNetworkProvider()
        self._on_sample = on_sample
        self._on_log = on_log
        self._on_state_change = on_state_change
        self._interval_seconds = float(interval_seconds)
        self._clock = clock
        self._now_fn = now_fn

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self._running = False
        self._selected_interface = ALL_INTERFACES
        self._accumulated_elapsed = 0.0
        self._run_started_monotonic: Optional[float] = None
        self._prev_reading: Optional[CounterReading] = None
        self._prev_monotonic: Optional[float] = None

        self._session_bytes_sent = 0
        self._session_bytes_recv = 0
        self._session_packets_sent = 0
        self._session_packets_recv = 0
        self._peak_upload_bps = 0.0
        self._peak_download_bps = 0.0
        self._history: Deque[TrafficSample] = deque(maxlen=max_history)

        self._last_unavailable_logged = False
        self._last_link_down_logged = False

    @property
    def is_running(self) -> bool:
        """Return True when the background polling loop is active."""
        with self._lock:
            return self._running

    @property
    def selected_interface(self) -> str:
        """Return the currently selected interface name."""
        with self._lock:
            return self._selected_interface

    def list_interfaces(self) -> List[str]:
        """List available network interfaces from the underlying provider."""
        return self._provider.list_interfaces()

    def get_selected_interface_info(self) -> InterfaceInfo:
        """Return metadata for the currently selected interface."""
        iface = self.selected_interface
        return self._provider.get_interface_info(iface)

    def get_history(self) -> List[TrafficSample]:
        """Return a snapshot list of recorded traffic samples."""
        with self._lock:
            return list(self._history)

    def get_elapsed_seconds(self) -> float:
        """Return total active monitoring duration in seconds for the current session."""
        with self._lock:
            return self._compute_elapsed_locked(self._clock())

    def set_interface(self, interface_name: str) -> InterfaceInfo:
        """Switch the monitored interface and reset session baselines cleanly."""
        if not interface_name:
            raise ValueError("interface_name must be non-empty")

        with self._lock:
            changed = interface_name != self._selected_interface
            self._selected_interface = interface_name
            if changed:
                self._reset_session_locked(keep_running_clock=self._running)

        info = self._provider.get_interface_info(interface_name)
        if changed:
            self._emit_log("INFO", f"Selected interface: {interface_name}")
            if self.is_running:
                self.sample_once()
        return info

    def start(self) -> bool:
        """Start periodic counter polling on a background daemon thread."""
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._stop_event.clear()
            self._run_started_monotonic = self._clock()
            # Clear stale baseline from any previous paused session to prevent rate spikes.
            self._prev_reading = None
            self._prev_monotonic = None
            iface = self._selected_interface

        self._emit_state_change(True)
        self._emit_log("INFO", f"Monitoring started on '{iface}'.")
        # Record an immediate baseline sample so the UI updates right away.
        self.sample_once()

        worker = threading.Thread(
            target=self._run_loop,
            name="NetworkMonitorWorker",
            daemon=True,
        )
        with self._lock:
            if not self._running:
                return False
            self._worker = worker
        worker.start()
        return True

    def stop(self, timeout: float = 2.0) -> bool:
        """Signal the polling thread to stop and wait briefly for clean termination."""
        worker: Optional[threading.Thread] = None
        with self._lock:
            if not self._running:
                return False
            now_mono = self._clock()
            self._accumulated_elapsed = self._compute_elapsed_locked(now_mono)
            self._run_started_monotonic = None
            self._prev_reading = None
            self._prev_monotonic = None
            self._running = False
            self._stop_event.set()
            worker = self._worker
            self._worker = None

        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=timeout)

        self._emit_state_change(False)
        self._emit_log("INFO", "Monitoring stopped.")
        return True

    def reset_statistics(self) -> None:
        """Reset cumulative session counters, peak rates, duration, and sample history."""
        with self._lock:
            self._reset_session_locked(keep_running_clock=self._running)
            is_running = self._running

        self._emit_log("INFO", "Session statistics reset.")
        if is_running:
            self.sample_once()

    def sample_once(self) -> TrafficSample:
        """Collect one counter snapshot, compute rates from previous baseline, and notify."""
        with self._lock:
            iface_name = self._selected_interface

        iface_info = self._provider.get_interface_info(iface_name)
        reading = self._provider.read_counters(iface_name)
        now_mono = self._clock()
        timestamp = self._now_fn()

        pending_logs: List[Tuple[str, str]] = []
        with self._lock:
            # Guard against an interface switch occurring while fetching provider data.
            if iface_name != self._selected_interface:
                iface_name = self._selected_interface
                iface_info = self._provider.get_interface_info(iface_name)
                reading = self._provider.read_counters(iface_name)

            elapsed_session = self._compute_elapsed_locked(now_mono)

            if reading is None:
                sample = self._handle_missing_reading_locked(
                    timestamp=timestamp,
                    elapsed_session=elapsed_session,
                    iface_name=iface_name,
                    iface_info=iface_info,
                    pending_logs=pending_logs,
                )
            else:
                sample = self._handle_valid_reading_locked(
                    timestamp=timestamp,
                    now_mono=now_mono,
                    elapsed_session=elapsed_session,
                    iface_name=iface_name,
                    iface_info=iface_info,
                    reading=reading,
                    pending_logs=pending_logs,
                )

            self._history.append(sample)

        for level, msg in pending_logs:
            self._emit_log(level, msg)
        self._emit_sample(sample)
        return sample

    def _run_loop(self) -> None:
        """Background worker loop polling counters once every configured interval."""
        next_tick = self._clock() + self._interval_seconds
        while not self._stop_event.is_set():
            wait_duration = max(0.05, next_tick - self._clock())
            if self._stop_event.wait(timeout=wait_duration):
                break

            try:
                self.sample_once()
            except Exception as exc:
                logger.exception("Unexpected error in monitoring loop: %s", exc)
                self._emit_log("ERROR", f"Monitoring error: {exc}")

            next_tick += self._interval_seconds
            current = self._clock()
            if next_tick < current:
                # Re-align schedule after OS sleep/hibernate without burst catch-up ticks.
                next_tick = current + self._interval_seconds

    def _compute_elapsed_locked(self, now_mono: float) -> float:
        """Compute total elapsed active monitoring seconds (caller holds _lock)."""
        if self._run_started_monotonic is None:
            return self._accumulated_elapsed
        return self._accumulated_elapsed + max(0.0, now_mono - self._run_started_monotonic)

    def _reset_session_locked(self, keep_running_clock: bool) -> None:
        """Clear session counters and history (caller holds _lock)."""
        self._accumulated_elapsed = 0.0
        self._run_started_monotonic = self._clock() if keep_running_clock else None
        self._prev_reading = None
        self._prev_monotonic = None
        self._session_bytes_sent = 0
        self._session_bytes_recv = 0
        self._session_packets_sent = 0
        self._session_packets_recv = 0
        self._peak_upload_bps = 0.0
        self._peak_download_bps = 0.0
        self._history.clear()
        self._last_unavailable_logged = False
        self._last_link_down_logged = False

    def _handle_missing_reading_locked(
        self,
        timestamp: datetime,
        elapsed_session: float,
        iface_name: str,
        iface_info: InterfaceInfo,
        pending_logs: List[Tuple[str, str]],
    ) -> TrafficSample:
        """Produce a safe zero-rate sample when interface counters are unavailable."""
        if not self._last_unavailable_logged:
            pending_logs.append(
                ("WARNING", f"Interface '{iface_name}' counters are unavailable or disconnected.")
            )
            self._last_unavailable_logged = True

        # Reset baseline so reconnection establishes a clean starting point.
        self._prev_reading = None
        self._prev_monotonic = None

        return TrafficSample(
            timestamp=timestamp,
            elapsed_seconds=elapsed_session,
            interface_name=iface_name,
            interface_up=iface_info.is_up,
            interface_available=False,
            upload_bps=0.0,
            download_bps=0.0,
            upload_mbps=0.0,
            download_mbps=0.0,
            packets_sent_per_sec=0.0,
            packets_recv_per_sec=0.0,
            session_bytes_sent=self._session_bytes_sent,
            session_bytes_recv=self._session_bytes_recv,
            session_packets_sent=self._session_packets_sent,
            session_packets_recv=self._session_packets_recv,
            total_bytes_sent=0,
            total_bytes_recv=0,
            total_packets_sent=0,
            total_packets_recv=0,
            errin=0,
            errout=0,
            dropin=0,
            dropout=0,
            peak_upload_bps=self._peak_upload_bps,
            peak_download_bps=self._peak_download_bps,
            status_message="Interface Unavailable",
        )

    def _handle_valid_reading_locked(
        self,
        timestamp: datetime,
        now_mono: float,
        elapsed_session: float,
        iface_name: str,
        iface_info: InterfaceInfo,
        reading: CounterReading,
        pending_logs: List[Tuple[str, str]],
    ) -> TrafficSample:
        """Compute delta throughput and cumulative session metrics from raw counters."""
        if self._last_unavailable_logged:
            pending_logs.append(("INFO", f"Interface '{iface_name}' is available again."))
            self._last_unavailable_logged = False

        if iface_info.is_up is False and not self._last_link_down_logged:
            pending_logs.append(("WARNING", f"Interface '{iface_name}' link is down."))
            self._last_link_down_logged = True
        elif iface_info.is_up is True and self._last_link_down_logged:
            pending_logs.append(("INFO", f"Interface '{iface_name}' link is up."))
            self._last_link_down_logged = False

        upload_bps = 0.0
        download_bps = 0.0
        pkt_sent_pps = 0.0
        pkt_recv_pps = 0.0

        if self._prev_reading is not None and self._prev_monotonic is not None:
            dt = now_mono - self._prev_monotonic
            if dt <= 0:
                dt = 1e-6

            if (
                reading.bytes_sent < self._prev_reading.bytes_sent
                or reading.bytes_recv < self._prev_reading.bytes_recv
            ):
                pending_logs.append(
                    ("INFO", f"OS counter reset detected on '{iface_name}'; clamping delta to zero.")
                )

            delta_sent = max(0, reading.bytes_sent - self._prev_reading.bytes_sent)
            delta_recv = max(0, reading.bytes_recv - self._prev_reading.bytes_recv)
            delta_pkt_sent = max(0, reading.packets_sent - self._prev_reading.packets_sent)
            delta_pkt_recv = max(0, reading.packets_recv - self._prev_reading.packets_recv)

            upload_bps = delta_sent / dt
            download_bps = delta_recv / dt
            pkt_sent_pps = delta_pkt_sent / dt
            pkt_recv_pps = delta_pkt_recv / dt

            self._session_bytes_sent += delta_sent
            self._session_bytes_recv += delta_recv
            self._session_packets_sent += delta_pkt_sent
            self._session_packets_recv += delta_pkt_recv

            self._peak_upload_bps = max(self._peak_upload_bps, upload_bps)
            self._peak_download_bps = max(self._peak_download_bps, download_bps)

        self._prev_reading = reading
        self._prev_monotonic = now_mono

        status_message = (
            "Interface Down (Disconnected)"
            if iface_info.is_up is False
            else "Monitoring"
        )

        return TrafficSample(
            timestamp=timestamp,
            elapsed_seconds=elapsed_session,
            interface_name=iface_name,
            interface_up=iface_info.is_up,
            interface_available=True,
            upload_bps=upload_bps,
            download_bps=download_bps,
            upload_mbps=bytes_per_sec_to_mbps(upload_bps),
            download_mbps=bytes_per_sec_to_mbps(download_bps),
            packets_sent_per_sec=pkt_sent_pps,
            packets_recv_per_sec=pkt_recv_pps,
            session_bytes_sent=self._session_bytes_sent,
            session_bytes_recv=self._session_bytes_recv,
            session_packets_sent=self._session_packets_sent,
            session_packets_recv=self._session_packets_recv,
            total_bytes_sent=reading.bytes_sent,
            total_bytes_recv=reading.bytes_recv,
            total_packets_sent=reading.packets_sent,
            total_packets_recv=reading.packets_recv,
            errin=reading.errin,
            errout=reading.errout,
            dropin=reading.dropin,
            dropout=reading.dropout,
            peak_upload_bps=self._peak_upload_bps,
            peak_download_bps=self._peak_download_bps,
            status_message=status_message,
        )

    def _emit_sample(self, sample: TrafficSample) -> None:
        if self._on_sample is not None:
            self._on_sample(sample)

    def _emit_log(self, level: str, message: str) -> None:
        log_fn = getattr(logger, level.lower(), logger.info)
        log_fn("%s", message)
        if self._on_log is not None:
            self._on_log(level, message)

    def _emit_state_change(self, running: bool) -> None:
        if self._on_state_change is not None:
            self._on_state_change(running)
