"""CSV export utilities for recorded network monitoring samples."""

import csv
from pathlib import Path
from typing import Sequence, Union

from network_monitor.models import TrafficSample

CSV_HEADERS = [
    "timestamp",
    "elapsed_seconds",
    "interface_name",
    "status",
    "interface_up",
    "interface_available",
    "upload_bytes_per_sec",
    "download_bytes_per_sec",
    "upload_mbps",
    "download_mbps",
    "packets_sent_per_sec",
    "packets_recv_per_sec",
    "session_bytes_sent",
    "session_bytes_recv",
    "session_packets_sent",
    "session_packets_recv",
    "os_total_bytes_sent",
    "os_total_bytes_recv",
    "os_total_packets_sent",
    "os_total_packets_recv",
    "errors_in",
    "errors_out",
    "drops_in",
    "drops_out",
    "peak_upload_bytes_per_sec",
    "peak_download_bytes_per_sec",
]


def export_samples_to_csv(
    samples: Sequence[TrafficSample],
    file_path: Union[str, Path],
) -> int:
    """Write recorded TrafficSample records to a UTF-8 CSV file.

    Returns the number of exported data rows. Raises ValueError if samples is empty.
    """
    if not samples:
        raise ValueError("No monitoring samples available to export.")

    target = Path(file_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    with target.open(mode="w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADERS)
        for sample in samples:
            writer.writerow(
                [
                    sample.timestamp.isoformat(timespec="seconds"),
                    f"{sample.elapsed_seconds:.2f}",
                    sample.interface_name,
                    sample.status_message,
                    "" if sample.interface_up is None else str(sample.interface_up),
                    str(sample.interface_available),
                    f"{sample.upload_bps:.2f}",
                    f"{sample.download_bps:.2f}",
                    f"{sample.upload_mbps:.4f}",
                    f"{sample.download_mbps:.4f}",
                    f"{sample.packets_sent_per_sec:.2f}",
                    f"{sample.packets_recv_per_sec:.2f}",
                    sample.session_bytes_sent,
                    sample.session_bytes_recv,
                    sample.session_packets_sent,
                    sample.session_packets_recv,
                    sample.total_bytes_sent,
                    sample.total_bytes_recv,
                    sample.total_packets_sent,
                    sample.total_packets_recv,
                    sample.errin,
                    sample.errout,
                    sample.dropin,
                    sample.dropout,
                    f"{sample.peak_upload_bps:.2f}",
                    f"{sample.peak_download_bps:.2f}",
                ]
            )

    return len(samples)
