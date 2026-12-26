"""Restart the live after a crash or reboot until STOP is pressed."""

from __future__ import annotations

import os
import sys
import time

from engine import (
    WATCHDOG_PID,
    clear_pid,
    ensure_dirs,
    is_live_running,
    live_wanted,
    log_line,
    process_alive,
    read_pid,
    start_supervisor,
    stop_requested,
    write_pid,
)


def already_running() -> bool:
    pid = read_pid(WATCHDOG_PID)
    from engine import helper_names

    return bool(pid and pid != os.getpid() and process_alive(pid, helper_names()))


def main() -> int:
    ensure_dirs()
    if already_running():
        return 0
    write_pid(WATCHDOG_PID, os.getpid())
    log_line("Watchdog started.")
    try:
        time.sleep(5)
        while True:
            if live_wanted() and not stop_requested() and not is_live_running():
                log_line("Watchdog restarting live.")
                try:
                    start_supervisor(user_start=False)
                except Exception as exc:
                    log_line(f"Watchdog restart failed: {exc}")
            time.sleep(5)
    finally:
        clear_pid(WATCHDOG_PID)


if __name__ == "__main__":
    sys.exit(main())
