"""Windows entry point for 24/7 Live Creator."""

from __future__ import annotations

import sys
import traceback


def _ensure_stdio() -> None:
    if sys.stdout is None:
        sys.stdout = open("nul", "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open("nul", "w", encoding="utf-8")


def _log_crash() -> None:
    try:
        from engine import LOGS, ensure_dirs, utc_now

        ensure_dirs()
        with (LOGS / "app.log").open("a", encoding="utf-8") as handle:
            handle.write(f"[{utc_now()}] {traceback.format_exc()}\n")
    except Exception:
        pass


def main() -> int:
    _ensure_stdio()
    try:
        return dispatch()
    except Exception:
        _log_crash()
        if not any(arg.startswith("--") for arg in sys.argv[1:]):
            try:
                from app import alert

                alert("24/7 Live Creator hit an error. Reopen the app from the Desktop or Start menu.")
            except Exception:
                pass
        return 1


def dispatch() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--yt-dlp"]:
        import yt_dlp

        sys.argv = ["yt-dlp", *args[1:]]
        yt_dlp.main()
        return 0
    if args[:1] == ["--engine"]:
        from engine import main as engine_main

        return engine_main(args[1:])
    if args[:1] == ["--supervisor"]:
        from supervisor import main as supervisor_main

        return supervisor_main()
    if args[:1] == ["--watchdog"]:
        from watchdog import main as watchdog_main

        return watchdog_main()
    if args[:1] == ["--stop"]:
        from engine import request_stop

        request_stop()
        return 0
    if args[:1] == ["--start"]:
        from start_live import main as start_main

        sys.argv = [sys.argv[0], *args[1:]]
        return start_main()
    from app import main as app_main

    app_main(open_ui="--server-only" not in args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
