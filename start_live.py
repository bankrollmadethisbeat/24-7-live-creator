"""Start the 24/7 live from START.bat."""

from __future__ import annotations

import sys

from engine import extract_stream_key, is_live_running, load_config, save_config, start_supervisor


def main() -> int:
    cfg = load_config()
    if len(sys.argv) > 1 and sys.argv[1].strip():
        cfg["playlist"] = sys.argv[1].strip()
        save_config(cfg)
    if is_live_running():
        print("Live is already running.")
        return 0
    if not str(cfg.get("playlist") or "").strip():
        print("No playlist saved. Open 24/7 Live Creator and paste a playlist first.")
        return 1
    if not extract_stream_key(str(cfg.get("stream_key") or "")):
        print("No stream key saved. Open 24/7 Live Creator and paste your YouTube stream key.")
        return 1
    try:
        start_supervisor()
    except Exception as exc:
        print(str(exc))
        return 1
    print("24/7 live starting. It stays on until you run STOP.bat.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
