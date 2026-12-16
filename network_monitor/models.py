"""Data models for network interface metadata, raw counters, and traffic samples."""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class InterfaceInfo:
    """Metadata describing a monitored network interface or aggregate view."""

    name: str
    is_up: Optional[bool]
    speed_mbps: Optional[int]
    mtu: Optional[int]
    ipv4_address: Optional[str]
    mac_address: Optional[str]
    is_available: bool = True


@dataclass(frozen=True)
class CounterReading:
    """Raw operating-system I/O counters for an interface at a single instant."""

    bytes_sent: int
    bytes_recv: int
    packets_sent: int
    packets_recv: int
    errin: int = 0
    errout: int = 0
    dropin: int = 0
    dropout: int = 0


@dataclass(frozen=True)
class TrafficSample:
    """Computed network throughput, packet rates, and totals for one sample interval."""

    timestamp: datetime
    elapsed_seconds: float
    interface_name: str
    interface_up: Optional[bool]
    interface_available: bool
    upload_bps: float
    download_bps: float
    upload_mbps: float
    download_mbps: float
    packets_sent_per_sec: float
    packets_recv_per_sec: float
    session_bytes_sent: int
    session_bytes_recv: int
    session_packets_sent: int
    session_packets_recv: int
    total_bytes_sent: int
    total_bytes_recv: int
    total_packets_sent: int
    total_packets_recv: int
    errin: int
    errout: int
    dropin: int
    dropout: int
    peak_upload_bps: float
    peak_download_bps: float
    status_message: str
