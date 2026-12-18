"""Launch the TaskMate Tkinter desktop client."""

from __future__ import annotations

import argparse
import tkinter as tk

from client.gui_app import TaskMateApp


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch the TaskMate desktop application.")
    parser.add_argument("--host", default="127.0.0.1", help="TaskMate server host (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=5050, help="TaskMate server port (default: 5050).")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    root = tk.Tk()
    TaskMateApp(root, host=args.host, port=args.port)
    root.mainloop()


if __name__ == "__main__":
    main()
