"""Thread-safe Tkinter monitoring dashboard and live bandwidth Canvas graph."""

from collections import deque
from datetime import datetime
import logging
import queue
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Deque, List, Optional, Tuple, Union

from network_monitor.exporter import export_samples_to_csv
from network_monitor.formatting import (
    bytes_per_sec_to_mbps,
    format_bytes,
    format_duration,
    format_mbps,
    format_packet_rate,
    format_speed,
)
from network_monitor.models import InterfaceInfo, TrafficSample
from network_monitor.monitor import ALL_INTERFACES, NetworkMonitorEngine

logger = logging.getLogger(__name__)

_GRAPH_HISTORY_POINTS = 60
_MAX_LOG_LINES = 250
_POLL_INTERVAL_MS = 100

_STATUS_COLORS = {
    "stopped": "#64748b",
    "monitoring": "#16a34a",
    "down": "#d97706",
    "unavailable": "#dc2626",
}


class BandwidthGraph(tk.Canvas):
    """Lightweight Tkinter Canvas widget plotting live upload/download speeds."""

    def __init__(self, master: tk.Misc, history_size: int = _GRAPH_HISTORY_POINTS) -> None:
        super().__init__(
            master,
            height=210,
            background="#0f172a",
            highlightthickness=1,
            highlightbackground="#334155",
        )
        self._history_size = history_size
        self._download_points: Deque[float] = deque(maxlen=history_size)
        self._upload_points: Deque[float] = deque(maxlen=history_size)
        self.bind("<Configure>", lambda _event: self.redraw())

    def append_sample(self, download_bps: float, upload_bps: float) -> None:
        """Append one throughput sample (bytes/sec) and redraw the chart."""
        self._download_points.append(max(0.0, float(download_bps)))
        self._upload_points.append(max(0.0, float(upload_bps)))
        self.redraw()

    def clear(self) -> None:
        """Clear all plotted points and redraw empty grid."""
        self._download_points.clear()
        self._upload_points.clear()
        self.redraw()

    def redraw(self) -> None:
        """Render gridlines, Y-axis scale, upload/download polylines, and legend."""
        self.delete("all")
        width = max(self.winfo_width(), 320)
        height = max(self.winfo_height(), 180)

        pad_left = 74
        pad_right = 18
        pad_top = 28
        pad_bottom = 26
        plot_w = max(width - pad_left - pad_right, 60)
        plot_h = max(height - pad_top - pad_bottom, 50)

        max_rate = max(
            max(self._download_points, default=0.0),
            max(self._upload_points, default=0.0),
            10 * 1024.0,  # Keep a readable minimum 10 KB/s ceiling when idle.
        )
        y_ceiling = max_rate * 1.15

        # Draw horizontal gridlines and Y-axis throughput labels.
        grid_steps = 4
        for step in range(grid_steps + 1):
            ratio = step / grid_steps
            y = pad_top + plot_h * (1.0 - ratio)
            value_bps = y_ceiling * ratio
            self.create_line(
                pad_left,
                y,
                pad_left + plot_w,
                y,
                fill="#1e293b",
                dash=(3, 3) if step > 0 else (),
            )
            self.create_text(
                pad_left - 8,
                y,
                text=format_speed(value_bps),
                anchor="e",
                fill="#94a3b8",
                font=("TkDefaultFont", 8),
            )

        # Draw vertical gridlines roughly every 15 samples.
        for fraction in (0.25, 0.5, 0.75, 1.0):
            x = pad_left + plot_w * fraction
            self.create_line(x, pad_top, x, pad_top + plot_h, fill="#1e293b", dash=(2, 4))

        # Plot axes border and X-axis time window label.
        self.create_rectangle(
            pad_left,
            pad_top,
            pad_left + plot_w,
            pad_top + plot_h,
            outline="#334155",
        )
        self.create_text(
            pad_left,
            height - 10,
            text=f"Older (-{self._history_size}s)",
            anchor="w",
            fill="#64748b",
            font=("TkDefaultFont", 8),
        )
        self.create_text(
            pad_left + plot_w,
            height - 10,
            text="Now",
            anchor="e",
            fill="#64748b",
            font=("TkDefaultFont", 8),
        )

        # Draw legend at top-left above plot area.
        self.create_rectangle(pad_left, 8, pad_left + 10, 18, fill="#38bdf8", outline="")
        self.create_text(
            pad_left + 15,
            13,
            text="Download",
            anchor="w",
            fill="#e2e8f0",
            font=("TkDefaultFont", 9, "bold"),
        )
        self.create_rectangle(pad_left + 90, 8, pad_left + 100, 18, fill="#34d399", outline="")
        self.create_text(
            pad_left + 105,
            13,
            text="Upload",
            anchor="w",
            fill="#e2e8f0",
            font=("TkDefaultFont", 9, "bold"),
        )

        if len(self._download_points) < 2:
            hint = (
                "Baseline recorded — plotting begins on next 1s sample"
                if len(self._download_points) == 1
                else "Press Start to view real-time upload and download throughput"
            )
            self.create_text(
                pad_left + plot_w / 2,
                pad_top + plot_h / 2,
                text=hint,
                fill="#94a3b8",
                font=("TkDefaultFont", 9),
            )
            return

        self._draw_series(self._download_points, y_ceiling, pad_left, pad_top, plot_w, plot_h, "#38bdf8")
        self._draw_series(self._upload_points, y_ceiling, pad_left, pad_top, plot_w, plot_h, "#34d399")

    def _draw_series(
        self,
        series: Deque[float],
        y_ceiling: float,
        pad_left: int,
        pad_top: int,
        plot_w: float,
        plot_h: float,
        color: str,
    ) -> None:
        """Render a single time-series polyline aligned to the right edge."""
        count = len(series)
        if count < 2:
            return

        step_x = plot_w / max(self._history_size - 1, 1)
        start_offset = (self._history_size - count) * step_x
        coords: List[float] = []
        for idx, value in enumerate(series):
            x = pad_left + start_offset + idx * step_x
            ratio = min(max(value / y_ceiling, 0.0), 1.0)
            y = pad_top + plot_h * (1.0 - ratio)
            coords.extend((x, y))

        self.create_line(*coords, fill=color, width=2, smooth=False)


class NetworkMonitorApp:
    """Tkinter GUI dashboard controller for NetworkMonitorEngine."""

    def __init__(
        self,
        root: Union[tk.Tk, tk.Toplevel],
        engine: Optional[NetworkMonitorEngine] = None,
        auto_poll: bool = True,
    ) -> None:
        self.root = root
        self.root.title("Real-Time Network Monitoring Tool")
        self.root.minsize(920, 680)
        self._closing = False
        self._after_id: Optional[str] = None
        self._ui_queue: "queue.Queue[Tuple[str, object]]" = queue.Queue()

        self.engine = engine or NetworkMonitorEngine(
            on_sample=self._enqueue_sample,
            on_log=self._enqueue_log,
            on_state_change=self._enqueue_state,
        )
        # Re-bind callbacks if a caller provided an unattached engine.
        if engine is not None:
            self.engine._on_sample = self._enqueue_sample
            self.engine._on_log = self._enqueue_log
            self.engine._on_state_change = self._enqueue_state

        self._build_variables()
        self._build_layout()
        self._refresh_interfaces(initial=True)
        self._update_status_badge("Stopped", "stopped")
        self._update_button_states(running=False)
        self.append_log("INFO", "Dashboard initialized. Select an interface and press Start.")

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        if auto_poll:
            self._schedule_poll()

    def _build_variables(self) -> None:
        """Initialize Tkinter StringVars backing dashboard labels."""
        self.interface_var = tk.StringVar(value=ALL_INTERFACES)
        self.status_text_var = tk.StringVar(value="Stopped")
        self.duration_var = tk.StringVar(value="00:00:00")
        self.sample_count_var = tk.StringVar(value="0")

        # Selected interface metadata
        self.iface_state_var = tk.StringVar(value="N/A")
        self.iface_speed_var = tk.StringVar(value="N/A")
        self.iface_mtu_var = tk.StringVar(value="N/A")
        self.iface_ipv4_var = tk.StringVar(value="N/A")
        self.iface_mac_var = tk.StringVar(value="N/A")

        # Live throughput and totals
        self.upload_speed_var = tk.StringVar(value="0 B/s (0.00 Mbps)")
        self.download_speed_var = tk.StringVar(value="0 B/s (0.00 Mbps)")
        self.peak_upload_var = tk.StringVar(value="0 B/s (0.00 Mbps)")
        self.peak_download_var = tk.StringVar(value="0 B/s (0.00 Mbps)")

        self.session_sent_var = tk.StringVar(value="0 B (0 pkts | 0.0 pkt/s)")
        self.session_recv_var = tk.StringVar(value="0 B (0 pkts | 0.0 pkt/s)")
        self.os_total_sent_var = tk.StringVar(value="0 B (0 pkts)")
        self.os_total_recv_var = tk.StringVar(value="0 B (0 pkts)")
        self.errors_drops_var = tk.StringVar(value="In: 0 err / 0 drop | Out: 0 err / 0 drop")

    def _build_layout(self) -> None:
        """Build responsive grid layout with controls, metrics, graph, and log."""
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        container = ttk.Frame(self.root, padding=12)
        container.grid(row=0, column=0, sticky="nsew")
        container.columnconfigure(0, weight=1)
        container.rowconfigure(3, weight=3)
        container.rowconfigure(4, weight=2)

        self._build_control_bar(container)
        self._build_interface_panel(container)
        self._build_metrics_panels(container)
        self._build_graph_panel(container)
        self._build_log_panel(container)

        footer = ttk.Label(
            container,
            text="Monitors operating-system network counters via psutil (no packet capture or payload inspection).",
            foreground="#64748b",
        )
        footer.grid(row=5, column=0, sticky="w", pady=(6, 0))

    def _build_control_bar(self, parent: ttk.Frame) -> None:
        """Create top control strip for interface selection, actions, status, and timer."""
        bar = ttk.Frame(parent)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        bar.columnconfigure(7, weight=1)

        ttk.Label(bar, text="Interface:").grid(row=0, column=0, padx=(0, 6))
        self.interface_combo = ttk.Combobox(
            bar,
            textvariable=self.interface_var,
            state="readonly",
            width=28,
        )
        self.interface_combo.grid(row=0, column=1, padx=(0, 6))
        self.interface_combo.bind("<<ComboboxSelected>>", self._on_interface_selected)

        self.refresh_btn = ttk.Button(bar, text="Refresh", command=self.on_refresh_interfaces)
        self.refresh_btn.grid(row=0, column=2, padx=(0, 10))

        self.start_btn = ttk.Button(bar, text="Start", command=self.on_start)
        self.start_btn.grid(row=0, column=3, padx=(0, 4))

        self.stop_btn = ttk.Button(bar, text="Stop", command=self.on_stop)
        self.stop_btn.grid(row=0, column=4, padx=(0, 4))

        self.reset_btn = ttk.Button(bar, text="Reset Stats", command=self.on_reset)
        self.reset_btn.grid(row=0, column=5, padx=(0, 4))

        self.export_btn = ttk.Button(bar, text="Export CSV", command=self.on_export_csv)
        self.export_btn.grid(row=0, column=6, padx=(0, 10))

        status_frame = ttk.Frame(bar)
        status_frame.grid(row=0, column=8, sticky="e")

        self.status_dot = tk.Canvas(status_frame, width=12, height=12, highlightthickness=0)
        self.status_dot.grid(row=0, column=0, padx=(0, 5))
        self._dot_item = self.status_dot.create_oval(2, 2, 10, 10, fill=_STATUS_COLORS["stopped"], outline="")

        self.status_label = ttk.Label(
            status_frame,
            textvariable=self.status_text_var,
            font=("TkDefaultFont", 9, "bold"),
        )
        self.status_label.grid(row=0, column=1, padx=(0, 14))

        ttk.Label(status_frame, text="Duration:").grid(row=0, column=2, padx=(0, 4))
        ttk.Label(status_frame, textvariable=self.duration_var, font=("TkFixedFont", 9, "bold")).grid(
            row=0, column=3, padx=(0, 12)
        )

        ttk.Label(status_frame, text="Samples:").grid(row=0, column=4, padx=(0, 4))
        ttk.Label(status_frame, textvariable=self.sample_count_var, font=("TkFixedFont", 9)).grid(
            row=0, column=5
        )

    def _build_interface_panel(self, parent: ttk.Frame) -> None:
        """Create selected interface metadata strip."""
        panel = ttk.LabelFrame(parent, text="Network Interface Information", padding=(10, 6))
        panel.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        for col in range(10):
            panel.columnconfigure(col, weight=1 if col % 2 == 1 else 0)

        fields = [
            ("Link Status:", self.iface_state_var),
            ("Link Speed:", self.iface_speed_var),
            ("MTU:", self.iface_mtu_var),
            ("IPv4 Address:", self.iface_ipv4_var),
            ("MAC Address:", self.iface_mac_var),
        ]
        for idx, (label, var) in enumerate(fields):
            ttk.Label(panel, text=label, font=("TkDefaultFont", 9, "bold")).grid(
                row=0, column=idx * 2, sticky="w", padx=(0, 4)
            )
            ttk.Label(panel, textvariable=var).grid(
                row=0, column=idx * 2 + 1, sticky="w", padx=(0, 14)
            )

    def _build_metrics_panels(self, parent: ttk.Frame) -> None:
        """Create side-by-side live throughput and cumulative counter cards."""
        wrapper = ttk.Frame(parent)
        wrapper.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        wrapper.columnconfigure(0, weight=1)
        wrapper.columnconfigure(1, weight=1)

        speed_card = ttk.LabelFrame(wrapper, text="Real-Time Throughput", padding=(10, 8))
        speed_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        speed_card.columnconfigure(1, weight=1)

        speed_rows = [
            ("Upload Speed:", self.upload_speed_var, "#059669"),
            ("Download Speed:", self.download_speed_var, "#0284c7"),
            ("Peak Upload:", self.peak_upload_var, None),
            ("Peak Download:", self.peak_download_var, None),
        ]
        for row_idx, (label, var, accent) in enumerate(speed_rows):
            ttk.Label(speed_card, text=label, font=("TkDefaultFont", 9, "bold")).grid(
                row=row_idx, column=0, sticky="w", pady=2, padx=(0, 10)
            )
            lbl = ttk.Label(speed_card, textvariable=var, font=("TkFixedFont", 10, "bold" if accent else "normal"))
            if accent:
                lbl.configure(foreground=accent)
            lbl.grid(row=row_idx, column=1, sticky="w", pady=2)

        totals_card = ttk.LabelFrame(wrapper, text="Traffic & Packet Counters", padding=(10, 8))
        totals_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        totals_card.columnconfigure(1, weight=1)

        total_rows = [
            ("Session Sent:", self.session_sent_var),
            ("Session Received:", self.session_recv_var),
            ("OS Total Sent:", self.os_total_sent_var),
            ("OS Total Received:", self.os_total_recv_var),
            ("Errors / Drops:", self.errors_drops_var),
        ]
        for row_idx, (label, var) in enumerate(total_rows):
            ttk.Label(totals_card, text=label, font=("TkDefaultFont", 9, "bold")).grid(
                row=row_idx, column=0, sticky="w", pady=2, padx=(0, 10)
            )
            ttk.Label(totals_card, textvariable=var, font=("TkFixedFont", 9)).grid(
                row=row_idx, column=1, sticky="w", pady=2
            )

    def _build_graph_panel(self, parent: ttk.Frame) -> None:
        """Create the live bandwidth graph panel."""
        graph_frame = ttk.LabelFrame(
            parent,
            text=f"Live Bandwidth Graph (Last {_GRAPH_HISTORY_POINTS} Seconds)",
            padding=(8, 6),
        )
        graph_frame.grid(row=3, column=0, sticky="nsew", pady=(0, 8))
        graph_frame.columnconfigure(0, weight=1)
        graph_frame.rowconfigure(0, weight=1)

        self.graph = BandwidthGraph(graph_frame, history_size=_GRAPH_HISTORY_POINTS)
        self.graph.grid(row=0, column=0, sticky="nsew")

    def _build_log_panel(self, parent: ttk.Frame) -> None:
        """Create the read-only scrollable event log panel."""
        log_frame = ttk.LabelFrame(parent, text="Event Log", padding=(8, 6))
        log_frame.grid(row=4, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)

        self.log_box = tk.Text(
            log_frame,
            height=7,
            wrap="word",
            state="disabled",
            font=("TkFixedFont", 9),
        )
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=scrollbar.set)
        self.log_box.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

    def _enqueue_sample(self, sample: TrafficSample) -> None:
        self._ui_queue.put(("sample", sample))

    def _enqueue_log(self, level: str, message: str) -> None:
        self._ui_queue.put(("log", (level, message)))

    def _enqueue_state(self, running: bool) -> None:
        self._ui_queue.put(("state", running))

    def _schedule_poll(self) -> None:
        if not self._closing:
            self._after_id = self.root.after(_POLL_INTERVAL_MS, self._poll_queue)

    def _poll_queue(self) -> None:
        if self._closing:
            return
        self.process_pending_events()
        self._schedule_poll()

    def process_pending_events(self) -> int:
        """Drain queued worker updates on the Tkinter main thread. Returns processed count."""
        processed = 0
        while True:
            try:
                kind, payload = self._ui_queue.get_nowait()
            except queue.Empty:
                break

            if kind == "sample":
                self._apply_sample(payload)  # type: ignore[arg-type]
            elif kind == "log":
                level, message = payload  # type: ignore[misc]
                self.append_log(level, message)
            elif kind == "state":
                self._update_button_states(bool(payload))
                if not payload:
                    self._update_status_badge("Stopped", "stopped")
            processed += 1
        return processed

    def on_start(self) -> None:
        """Start monitoring on the selected interface."""
        try:
            self.engine.start()
        except Exception as exc:
            logger.exception("Failed to start monitor: %s", exc)
            self.append_log("ERROR", f"Failed to start monitoring: {exc}")
            messagebox.showerror("Start Error", f"Could not start monitoring:\n{exc}")
        self.process_pending_events()

    def on_stop(self) -> None:
        """Stop background monitoring."""
        self.engine.stop()
        self.process_pending_events()

    def on_reset(self) -> None:
        """Reset session statistics, duration, and live graph data."""
        self.engine.reset_statistics()
        self.graph.clear()
        self._reset_display_fields()
        self.process_pending_events()

    def on_refresh_interfaces(self) -> None:
        """Refresh the interface dropdown list and selected NIC metadata."""
        self._refresh_interfaces(initial=False)
        self.append_log("INFO", "Refreshed network interface list.")

    def on_export_csv(self) -> None:
        """Prompt for a file path and export recorded samples to CSV."""
        samples = self.engine.get_history()
        if not samples:
            messagebox.showinfo(
                "No Data to Export",
                "No monitoring samples have been collected yet. Start monitoring first.",
            )
            return

        safe_iface = re.sub(r"[^A-Za-z0-9_-]+", "_", self.engine.selected_interface).strip("_") or "all"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"network_stats_{safe_iface}_{timestamp}.csv"

        file_path = filedialog.asksaveasfilename(
            title="Export Network Monitoring Statistics",
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not file_path:
            return

        try:
            row_count = export_samples_to_csv(samples, file_path)
            self.append_log("INFO", f"Exported {row_count} sample(s) to '{file_path}'.")
            messagebox.showinfo("Export Complete", f"Exported {row_count} samples to:\n{file_path}")
        except OSError as exc:
            logger.exception("CSV export failed: %s", exc)
            self.append_log("ERROR", f"CSV export failed: {exc}")
            messagebox.showerror("Export Failed", f"Could not save CSV file:\n{exc}")

    def _on_interface_selected(self, _event: Optional[tk.Event] = None) -> None:
        """Handle interface combobox selection changes."""
        selected = self.interface_var.get()
        if not selected:
            return
        self.graph.clear()
        self._reset_display_fields()
        info = self.engine.set_interface(selected)
        self._apply_interface_info(info)
        self.process_pending_events()

    def _refresh_interfaces(self, initial: bool) -> None:
        """Populate interface combobox and update metadata for the active interface."""
        interfaces = self.engine.list_interfaces()
        current = self.interface_var.get() or ALL_INTERFACES

        if current not in interfaces:
            if not initial and self.engine.is_running:
                interfaces = list(interfaces) + [current]
            else:
                current = ALL_INTERFACES
                self.engine.set_interface(current)

        self.interface_combo["values"] = interfaces
        self.interface_var.set(current)
        self._apply_interface_info(self.engine.get_selected_interface_info())

    def _apply_interface_info(self, info: InterfaceInfo) -> None:
        """Update the selected interface metadata strip."""
        if info.name == ALL_INTERFACES:
            state_str = "Aggregate (Active)" if info.is_up else "Aggregate (No Active NICs)"
        elif not info.is_available and info.is_up is None:
            state_str = "Unavailable"
        elif info.is_up is True:
            state_str = "UP"
        elif info.is_up is False:
            state_str = "DOWN"
        else:
            state_str = "Unknown"

        self.iface_state_var.set(state_str)
        self.iface_speed_var.set(f"{info.speed_mbps} Mbps" if info.speed_mbps else "N/A")
        self.iface_mtu_var.set(f"{info.mtu} B" if info.mtu else "N/A")
        self.iface_ipv4_var.set(info.ipv4_address or "N/A")
        self.iface_mac_var.set(info.mac_address or "N/A")

    def _apply_sample(self, sample: TrafficSample) -> None:
        """Update dashboard metrics, status indicator, interface metadata, and graph."""
        upload_text = (
            f"{format_speed(sample.upload_bps)}  ({format_mbps(sample.upload_mbps)})  "
            f"[{int(round(sample.upload_bps)):,} B/s]"
        )
        download_text = (
            f"{format_speed(sample.download_bps)}  ({format_mbps(sample.download_mbps)})  "
            f"[{int(round(sample.download_bps)):,} B/s]"
        )
        self.upload_speed_var.set(upload_text)
        self.download_speed_var.set(download_text)

        self.peak_upload_var.set(
            f"{format_speed(sample.peak_upload_bps)}  "
            f"({format_mbps(bytes_per_sec_to_mbps(sample.peak_upload_bps))})"
        )
        self.peak_download_var.set(
            f"{format_speed(sample.peak_download_bps)}  "
            f"({format_mbps(bytes_per_sec_to_mbps(sample.peak_download_bps))})"
        )

        self.session_sent_var.set(
            f"{format_bytes(sample.session_bytes_sent)}  "
            f"({sample.session_packets_sent:,} pkts | {format_packet_rate(sample.packets_sent_per_sec)})"
        )
        self.session_recv_var.set(
            f"{format_bytes(sample.session_bytes_recv)}  "
            f"({sample.session_packets_recv:,} pkts | {format_packet_rate(sample.packets_recv_per_sec)})"
        )
        self.os_total_sent_var.set(
            f"{format_bytes(sample.total_bytes_sent)}  ({sample.total_packets_sent:,} pkts)"
        )
        self.os_total_recv_var.set(
            f"{format_bytes(sample.total_bytes_recv)}  ({sample.total_packets_recv:,} pkts)"
        )
        self.errors_drops_var.set(
            f"In: {sample.errin:,} err / {sample.dropin:,} drop | "
            f"Out: {sample.errout:,} err / {sample.dropout:,} drop"
        )

        self.duration_var.set(format_duration(sample.elapsed_seconds))
        history_len = len(self.engine.get_history())
        self.sample_count_var.set(str(history_len))
        self.export_btn.configure(state="normal" if history_len > 0 else "disabled")

        if not sample.interface_available:
            self._update_status_badge(sample.status_message, "unavailable")
        elif sample.interface_up is False:
            self._update_status_badge(sample.status_message, "down")
        else:
            self._update_status_badge(sample.status_message, "monitoring")

        self._apply_interface_info(self.engine.get_selected_interface_info())
        self.graph.append_sample(sample.download_bps, sample.upload_bps)

    def _reset_display_fields(self) -> None:
        """Reset displayed throughput and session totals back to initial zero state."""
        self.duration_var.set("00:00:00")
        self.sample_count_var.set("0")
        self.upload_speed_var.set("0 B/s (0.00 Mbps)")
        self.download_speed_var.set("0 B/s (0.00 Mbps)")
        self.peak_upload_var.set("0 B/s (0.00 Mbps)")
        self.peak_download_var.set("0 B/s (0.00 Mbps)")
        self.session_sent_var.set("0 B (0 pkts | 0.0 pkt/s)")
        self.session_recv_var.set("0 B (0 pkts | 0.0 pkt/s)")
        self.os_total_sent_var.set("0 B (0 pkts)")
        self.os_total_recv_var.set("0 B (0 pkts)")
        self.errors_drops_var.set("In: 0 err / 0 drop | Out: 0 err / 0 drop")
        self.export_btn.configure(state="disabled")

    def _update_status_badge(self, text: str, state_key: str) -> None:
        """Update status indicator dot color and status text."""
        color = _STATUS_COLORS.get(state_key, _STATUS_COLORS["stopped"])
        self.status_text_var.set(text)
        self.status_dot.itemconfigure(self._dot_item, fill=color)

    def _update_button_states(self, running: bool) -> None:
        """Synchronize Start/Stop/Export button availability with monitor state."""
        self.start_btn.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(state="normal" if running else "disabled")
        has_samples = len(self.engine.get_history()) > 0
        self.export_btn.configure(state="normal" if has_samples else "disabled")

    def append_log(self, level: str, message: str) -> None:
        """Append a timestamped log entry to the read-only Event Log widget."""
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{stamp}] [{level.upper()}] {message}\n"
        self.log_box.configure(state="normal")
        self.log_box.insert(tk.END, line)

        line_count = int(self.log_box.index("end-1c").split(".")[0])
        if line_count > _MAX_LOG_LINES:
            excess = line_count - _MAX_LOG_LINES
            self.log_box.delete("1.0", f"{excess + 1}.0")

        self.log_box.see(tk.END)
        self.log_box.configure(state="disabled")

    def on_close(self) -> None:
        """Stop monitoring cleanly and destroy the Tkinter root window."""
        if self._closing:
            return
        self._closing = True
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

        self.engine.stop(timeout=2.0)
        self.root.destroy()
