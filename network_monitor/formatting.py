"""Formatting utilities for byte counts, bandwidth rates, packet rates, and durations."""

from typing import Tuple

_BYTE_UNITS: Tuple[str, ...] = ("B", "KB", "MB", "GB", "TB", "PB")


def _scale_bytes(value: float) -> Tuple[float, str]:
    """Scale a non-negative byte value into binary (1024-based) display units."""
    scaled = max(0.0, float(value))
    for unit in _BYTE_UNITS[:-1]:
        if scaled < 1024.0:
            return scaled, unit
        scaled /= 1024.0
    return scaled, _BYTE_UNITS[-1]


def format_bytes(num_bytes: float) -> str:
    """Format a byte count into a human-readable binary unit string (e.g., '1.50 MB')."""
    scaled, unit = _scale_bytes(num_bytes)
    if unit == "B":
        return f"{int(round(scaled)):,} B"
    return f"{scaled:.2f} {unit}"


def format_speed(bytes_per_sec: float) -> str:
    """Format a byte-per-second throughput rate into readable units (e.g., '125.4 KB/s')."""
    scaled, unit = _scale_bytes(bytes_per_sec)
    if unit == "B":
        return f"{int(round(scaled)):,} B/s"
    if scaled >= 100.0:
        return f"{scaled:.1f} {unit}/s"
    return f"{scaled:.2f} {unit}/s"


def bytes_per_sec_to_mbps(bytes_per_sec: float) -> float:
    """Convert bytes/second to megabits/second using decimal telecom units (10^6 bps)."""
    safe_bps = max(0.0, float(bytes_per_sec))
    return (safe_bps * 8.0) / 1_000_000.0


def format_mbps(mbps: float) -> str:
    """Format a megabits-per-second throughput rate."""
    return f"{max(0.0, float(mbps)):.2f} Mbps"


def format_packet_rate(packets_per_sec: float) -> str:
    """Format a packet rate in packets per second."""
    safe_pps = max(0.0, float(packets_per_sec))
    if safe_pps >= 100.0:
        return f"{int(round(safe_pps)):,} pkt/s"
    return f"{safe_pps:.1f} pkt/s"


def format_duration(seconds: float) -> str:
    """Format an elapsed duration in seconds as HH:MM:SS."""
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"
