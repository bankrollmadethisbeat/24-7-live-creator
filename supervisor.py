"""Keep the live engine running until STOP is requested."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time

from engine import (
    CREATE_NO_WINDOW,
    ENGINE_PID,
    LOGS,
    SUPERVISOR_PID,
    clear_pid,
    clear_stop_flag,
    ensure_dirs,
    load_config,
    log_line,
    process_alive,
    launch_command,
    prepare_requested,
    read_pid,
    set_prepare,
    set_wanted,
    stop_requested,
    write_pid,
    write_status,
    ROOT,
)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_AWAYMODE_REQUIRED = 0x00000040


def set_sleep_block(enabled: bool) -> None:
    try:
        if enabled:
            ctypes.windll.kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
            )
        else:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    except Exception:
        pass


def already_running() -> bool:
    pid = read_pid(SUPERVISOR_PID)
    from engine import helper_names

    return bool(pid and pid != os.getpid() and process_alive(pid, helper_names()))


def main() -> int:
    ensure_dirs()
    if already_running():
        log_line("Supervisor already running.")
        return 0
    write_pid(SUPERVISOR_PID, os.getpid())
    clear_stop_flag()
    cfg = load_config()
    prevent_sleep = bool(cfg.get("prevent_sleep", True))
    preparing = prepare_requested()
    log_line("Supervisor started. Preparing videos." if preparing else "Supervisor started. Live stays on until STOP.")
    write_status(state="preparing", message="Preparing videos..." if preparing else "Starting 24/7 live...")
    try:
        while not stop_requested():
            if prevent_sleep:
                set_sleep_block(True)
            log_path = LOGS / "engine.log"
            with log_path.open("a", encoding="utf-8") as log:
                proc = subprocess.Popen(
                    launch_command("engine", ["--prepare"] if preparing else None),
                    cwd=str(ROOT),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    creationflags=CREATE_NO_WINDOW,
                )
            write_pid(ENGINE_PID, proc.pid)
            while proc.poll() is None:
                if stop_requested():
                    proc.terminate()
                    break
                if prevent_sleep:
                    set_sleep_block(True)
                time.sleep(1)
            code = proc.wait()
            if stop_requested():
                break
            if code == 0:
                break
            if code == 2:
                log_line("Engine stopped on a setup error. Fix it, then start again.")
                set_wanted(False)
                set_prepare(False)
                break
            log_line(f"Engine exited with code {code}. Restarting in 5 seconds...")
            write_status(state="reconnecting", message="Live helper crashed. Restarting...")
            time.sleep(5)
        if preparing and not stop_requested():
            set_prepare(False)
        elif not preparing:
            write_status(state="idle", message="Live stopped", now_playing="", live_since="")
        log_line("Supervisor stopped.")
        return 0
    finally:
        set_sleep_block(False)
        clear_pid(SUPERVISOR_PID)


if __name__ == "__main__":
    sys.exit(main())
