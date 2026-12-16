# Real-Time Network Monitoring Tool

A lightweight, cross-platform desktop network monitoring dashboard built with **Python**, **psutil**, and **Tkinter**.

---

## Project Overview

The **Real-Time Network Monitoring Tool** reads operating-system network interface statistics and presents real-time upload/download throughput, packet rates, cumulative traffic totals, interface metadata, and live bandwidth graphs in a responsive desktop GUI.

> **Scope & Safety Note:** This application monitors operating-system network interface counters (`psutil.net_io_counters`, `psutil.net_if_stats`, `psutil.net_if_addrs`). It is **not** a packet sniffer, does **not** use raw sockets, does **not** inspect packet payloads, and does **not** perform traffic manipulation.

---

## Key Features

- **Real-Time Throughput Monitoring (1-Second Refresh)**
  - Live upload and download speeds displayed simultaneously in human-readable units (`B/s`, `KB/s`, `MB/s`, `GB/s`), **Mbps**, and raw bytes/sec (`B/s`).
  - Peak upload and download speed tracking for the active session.
- **Traffic, Packet, and Interface Error Counters**
  - Session bytes sent/received and session packets sent/received (with live `pkt/s` rates).
  - OS-level cumulative bytes and packets sent/received since system/NIC boot.
  - Inbound/outbound interface error (`errin`, `errout`) and packet drop (`dropin`, `dropout`) counts.
- **Per-Interface Selection & NIC Metadata**
  - Monitor an aggregate view (`All Interfaces`) or select a specific physical/virtual network adapter (`Ethernet`, `Wi-Fi`, `eth0`, `wlan0`, VPN, loopback, etc.).
  - Refresh interface list on demand and inspect link status (`UP`/`DOWN`), link speed (`Mbps`), MTU (`bytes`), IPv4 address, and MAC address.
- **Live Bandwidth Graph**
  - Built-in Tkinter `Canvas` time-series chart displaying the last 60 seconds of upload and download throughput with auto-scaling Y-axis labels.
- **Resilient & Thread-Safe Architecture**
  - Background polling thread communicates with the Tkinter UI thread exclusively through a thread-safe `queue.Queue` and `root.after()`.
  - Handles disconnected links (`DOWN`), missing/unplugged interfaces (`Interface Unavailable`), zero counters, and OS counter resets without crashing or producing negative spikes.
  - Clean `Stop`, `Reset Stats`, monitoring duration timer (`HH:MM:SS`), status indicator dot, timestamped Event Log, and graceful window shutdown.
- **CSV Statistics Export**
  - Export recorded session telemetry to UTF-8 CSV files for reporting or post-analysis.

---

## Technologies Used

| Component | Technology | Purpose |
| :--- | :--- | :--- |
| Language | Python 3.9+ | Core application and modular architecture |
| System Telemetry | `psutil` | Cross-platform NIC I/O counters, link state, and addresses |
| Desktop GUI & Charting | `tkinter` / `ttk` / `Canvas` | Dashboard layout and lightweight 60-second live graph |
| Concurrency | `threading`, `queue` | Non-blocking 1s polling and thread-safe UI updates |
| Data Export & Logging | `csv`, `logging` | Session CSV export and structured diagnostic logs |
| Testing | `unittest` | Unit tests for counter math, formatting, export, and UI |

---

## Networking Concepts Demonstrated

- **OSI Layer 1 / Layer 2 Interface Attributes:** Link operational state (`UP`/`DOWN`), negotiated link speed (`Mbps`), Maximum Transmission Unit (MTU), and MAC addressing.
- **OSI Layer 3 Addressing:** IPv4 interface address discovery (`AF_INET`).
- **Bytes vs. Bits Throughput Units:** Distinguishing storage/byte rates (`KB/s`, `MB/s`, binary base-1024) from network bandwidth rates (`Mbps`, decimal base-$10^6$ bits/sec).
- **Cumulative Monotonic Counters vs. Sampled Rates:** Understanding how OS kernels expose monotonically increasing byte/packet counters and deriving instantaneous throughput rates across time intervals.
- **Interface Health Indicators:** Observing receive/transmit errors (`errin`, `errout`) and dropped packets (`dropin`, `dropout`) reported by the NIC driver/OS stack.

---

## Architecture Diagram

```text
+-----------------------------------+
|      Operating System / NIC       |
|  (net_io_counters, net_if_stats,  |
|   net_if_addrs via psutil)        |
+-----------------+-----------------+
                  |
                  v
+-----------------------------------+
|      PsutilNetworkProvider        |
|  (network_monitor/monitor.py)     |
+-----------------+-----------------+
                  |
                  v
+-----------------------------------+
|       NetworkMonitorEngine        |
|  - Background polling thread (1s) |
|  - Monotonic clock delta math     |
|  - Session totals & peak tracking |
|  - Disconnection / reset handling |
+--------+-----------------+--------+
         |                 |
         v                 v
+----------------+   +--------------------+
|  queue.Queue   |   |  Sample History    |
| (thread-safe)  |   | (bounded deque)    |
+--------+-------+   +---------+----------+
         |                     |
         v (root.after poll)   v
+--------------------+  +-----------------+
| NetworkMonitorApp  |  | CSV Exporter    |
| & BandwidthGraph   |  | (exporter.py)   |
| (Tkinter main loop)|  +-----------------+
+--------------------+
```

---

## How Bandwidth Is Calculated

Operating systems expose **cumulative counters** (total bytes and packets transferred since boot or interface initialization), not instantaneous speeds. To compute throughput over each refresh interval:

1. Capture counter snapshot $C_1$ at monotonic timestamp $t_1$ (`time.monotonic()`).
2. Wait ~1 second (`interval_seconds = 1.0`) and capture snapshot $C_2$ at monotonic timestamp $t_2$.
3. Compute elapsed time and non-negative counter deltas:

$$\Delta t = t_2 - t_1$$

$$\Delta \text{bytes\_sent} = \max(0,\ C_2.\text{bytes\_sent} - C_1.\text{bytes\_sent})$$

$$\Delta \text{bytes\_recv} = \max(0,\ C_2.\text{bytes\_recv} - C_1.\text{bytes\_recv})$$

4. Compute throughput in bytes per second (`B/s`) and megabits per second (`Mbps`):

$$\text{Upload (B/s)} = \frac{\Delta \text{bytes\_sent}}{\Delta t}, \qquad \text{Download (B/s)} = \frac{\Delta \text{bytes\_recv}}{\Delta t}$$

$$\text{Mbps} = \frac{\text{Bytes/sec} \times 8}{1{,}000{,}000}$$

5. Human-readable byte rates (`KB/s`, `MB/s`, `GB/s`) scale bytes/sec using binary powers of `1024`, while bit rates (`Mbps`) use the networking standard of `1,000,000` bits per megabit.
6. Using `time.monotonic()` avoids negative intervals if the system clock changes, and clamping deltas with `max(0, ...)` prevents negative throughput spikes if an interface driver resets its counters.

---

## Project Directory Structure

```text
Network-Monitoring-Tool/
├── network_monitor/
│   ├── __init__.py        # Package exports and NullHandler logging setup
│   ├── exporter.py        # UTF-8 CSV export logic
│   ├── formatting.py      # Byte/speed/Mbps/packet-rate/duration formatters
│   ├── models.py          # InterfaceInfo, CounterReading, TrafficSample dataclasses
│   ├── monitor.py         # PsutilNetworkProvider and NetworkMonitorEngine
│   └── ui.py              # Thread-safe Tkinter dashboard and BandwidthGraph Canvas
├── tests/
│   ├── __init__.py
│   ├── test_exporter.py   # CSV export tests
│   ├── test_formatting.py # Unit scaling and formatting tests
│   ├── test_monitor.py    # Counter math, disconnection, reset, thread, and psutil tests
│   └── test_ui.py         # Headless Tkinter dashboard verification tests
├── .gitignore
├── LICENSE
├── README.md
├── realtime_monitor.py    # Application entry point
└── requirements.txt       # Python dependencies (psutil)
```

---

## Installation Requirements

- **Python:** 3.9 or higher (tested on Python 3.11)
- **Python package:** `psutil >= 5.9.0` (listed in `requirements.txt`)
- **GUI toolkit:** `tkinter` (included with standard Windows Python installers; may require a system package on minimal Linux distributions)
- **Permissions:** No administrator or `root` privileges required

---

## Setup Instructions for Windows

Open **PowerShell** or **Command Prompt** inside the project directory:

```powershell
git clone https://github.com/phani41/Network-Monitoring-Tool.git
cd Network-Monitoring-Tool

python -m venv .venv
.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

> **Note:** On Windows, ensure you did not uncheck `tcl/tk and IDLE` during Python installation.

---

## Setup Instructions for Linux

1. Install Python 3, `venv`, and Tkinter for your distribution:

   - **Ubuntu / Debian:**
     ```bash
     sudo apt update
     sudo apt install -y python3 python3-venv python3-pip python3-tk
     ```
   - **Fedora / RHEL:**
     ```bash
     sudo dnf install -y python3 python3-tkinter
     ```
   - **Arch Linux:**
     ```bash
     sudo pacman -S python tk
     ```

2. Clone the repository, create a virtual environment, and install dependencies:

   ```bash
   git clone https://github.com/phani41/Network-Monitoring-Tool.git
   cd Network-Monitoring-Tool

   python3 -m venv .venv
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

---

## How to Run the Application

With your virtual environment activated:

```bash
python realtime_monitor.py
```

To run the automated test suite:

```bash
python -m unittest discover -s tests -v
```

---

## Dashboard Feature Explanations

1. **Control Bar**
   - **Interface Dropdown & Refresh:** Select `All Interfaces` (aggregate system counters) or a specific NIC; click **Refresh** after connecting/disconnecting adapters (e.g., VPN or USB Ethernet).
   - **Start / Stop:** Starts or pauses the 1-second background counter polling thread.
   - **Reset Stats:** Clears session traffic totals, peak rates, duration timer, and graph history back to zero.
   - **Export CSV:** Saves all recorded session samples to a CSV file (enabled once at least one sample is recorded).
   - **Status Indicator, Duration, Samples:** Color-coded status dot (`Stopped`, `Monitoring`, `Interface Down (Disconnected)`, `Interface Unavailable`), elapsed session time (`HH:MM:SS`), and total recorded samples.
2. **Network Interface Information**
   - Shows `Link Status` (`UP` / `DOWN` / `Aggregate`), `Link Speed` (`Mbps` or `N/A`), `MTU`, `IPv4 Address`, and `MAC Address` for the selected interface.
3. **Real-Time Throughput & Traffic Counters**
   - Displays live `Upload Speed` and `Download Speed` in scaled units, `Mbps`, and `B/s`, alongside peak speeds, session totals, packet rates (`pkt/s`), OS cumulative totals, and NIC errors/drops.
4. **Live Bandwidth Graph**
   - Plots the most recent 60 seconds of download (blue) and upload (green) throughput with automatic vertical scaling.
5. **Event Log**
   - Displays timestamped operational events (start, stop, interface selection, link down/up transitions, unavailable NIC warnings, resets, and CSV exports).

---

## Example Output

### Sample Dashboard Readings

```text
Interface:       Wi-Fi
Link Status:     UP       Link Speed: 866 Mbps   MTU: 1500 B
IPv4 Address:    192.168.1.24                     MAC Address: 60-18-95-3F-E4-8D

Upload Speed:    125.0 KB/s  (1.02 Mbps)  [128,000 B/s]
Download Speed:  2.40 MB/s   (20.13 Mbps) [2,516,582 B/s]
Peak Upload:     340.5 KB/s  (2.79 Mbps)
Peak Download:   4.12 MB/s   (34.56 Mbps)

Session Sent:    4.85 MB     (5,420 pkts | 95.0 pkt/s)
Session Recv:    78.12 MB    (58,910 pkts | 1,640 pkt/s)
Errors / Drops:  In: 0 err / 0 drop | Out: 0 err / 0 drop
```

### Sample CSV Export

```csv
timestamp,elapsed_seconds,interface_name,status,interface_up,interface_available,upload_bytes_per_sec,download_bytes_per_sec,upload_mbps,download_mbps,packets_sent_per_sec,packets_recv_per_sec,session_bytes_sent,session_bytes_recv,session_packets_sent,session_packets_recv,os_total_bytes_sent,os_total_bytes_recv,os_total_packets_sent,os_total_packets_recv,errors_in,errors_out,drops_in,drops_out,peak_upload_bytes_per_sec,peak_download_bytes_per_sec
2026-12-16T15:35:10,5.00,Wi-Fi,Monitoring,True,True,125000.00,250000.00,1.0000,2.0000,100.00,200.00,500000,1000000,400,800,10000000,20000000,5000,9000,0,0,0,0,125000.00,250000.00
```

---

## Screenshots

> Replace the placeholders below with actual screenshots captured from your local desktop environment after running `python realtime_monitor.py`.

### Main Monitoring Dashboard
```text
[ Placeholder: screenshots/dashboard_overview.png ]
Capture showing active interface selection, live upload/download throughput,
60-second dual-line bandwidth graph, and timestamped Event Log.
```

### Interface Selection & Disconnected NIC Handling
```text
[ Placeholder: screenshots/interface_details.png ]
Capture showing Network Interface Information strip (UP/DOWN, Link Speed, MTU,
IPv4, MAC) and status indicator transitioning cleanly for an inactive adapter.
```

---

## Troubleshooting

| Issue | Cause | Resolution |
| :--- | :--- | :--- |
| `ModuleNotFoundError: No module named 'psutil'` | Dependency not installed in active Python environment | Activate your virtual environment and run `pip install -r requirements.txt`. |
| `ModuleNotFoundError: No module named '_tkinter'` (Linux) | Tk GUI bindings not installed with system Python | Install `python3-tk` (Debian/Ubuntu), `python3-tkinter` (Fedora), or `tk` (Arch). |
| `TclError: no display name and no $DISPLAY environment variable` | Running over headless SSH without X11/Wayland display | Run inside a desktop session, enable X11 forwarding (`ssh -X`), or use `xvfb-run`. |
| Link Speed shows `N/A` or `0 Mbps` | Interface is `DOWN`, virtual/loopback, or driver does not report speed | Normal for disconnected NICs, VPN tunnels, or loopback adapters. |
| No traffic spike when clicking `Start` | First sample establishes the counter baseline | Throughput is calculated starting on the next 1-second tick (`Δt ≈ 1s`). |

---

## Limitations

- **OS-Level Aggregate Only:** Reports counters per network interface (`psutil`) rather than per process, PID, port, or application protocol.
- **No Packet Inspection:** Does not capture packets, decode headers, or inspect payloads.
- **Polling Interval Resolution:** Samples once per second; sub-second micro-bursts are averaged across the 1-second interval.
- **GUI Environment Required:** Tkinter requires a graphical desktop environment (Windows, macOS, or Linux X11/Wayland).
- **In-Memory Sample Buffer:** Session sample history used for CSV export is capped at `86,400` samples (24 hours at 1 sample/sec) to bound memory usage during long runs.

---

## Future Improvements

- Configurable polling interval (e.g., `0.5s`, `1s`, `2s`, `5s`).
- Optional visual/audio threshold alerts when throughput or error/drop rates exceed limits.
- Dark/light theme toggle for the dashboard.
- Optional JSON export or rolling auto-save log file for long-term baselining.

---

## License and Attribution

This project is licensed under the **MIT License** — see [LICENSE](LICENSE) for full terms.

- **Original Project & License Attribution:** Copyright (c) 2025 Aakash G (from the original `Network Monitoring Tool` project).
- **Enhanced & Maintained Repository:** [phani41/Network-Monitoring-Tool](https://github.com/phani41/Network-Monitoring-Tool).
