"""Entry point for the Real-Time Network Monitoring Tool."""

import logging
import sys
import tkinter as tk
from tkinter import messagebox

from network_monitor.ui import NetworkMonitorApp


def configure_logging() -> None:
    """Configure application-wide console logging."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def main() -> int:
    """Launch the Tkinter Real-Time Network Monitoring dashboard."""
    configure_logging()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        logging.error("Unable to initialize graphical display (Tkinter): %s", exc)
        return 1

    try:
        NetworkMonitorApp(root)
        root.mainloop()
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        logging.exception("Fatal error in Network Monitoring Tool: %s", exc)
        try:
            messagebox.showerror("Fatal Error", f"Unexpected application error:\n{exc}")
        except tk.TclError:
            pass
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
