"""24/7 Live Creator window."""

from __future__ import annotations

import json
import mimetypes
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from updates import check_for_update, download_update_installer, install_downloaded_update
from version import APP_VERSION
from engine import (
    BUNDLE,
    ROOT,
    ensure_video_library,
    extract_stream_key,
    find_ffmpeg,
    mask_key,
    is_live_running,
    load_config,
    open_video_library,
    read_status,
    request_stop,
    reset_creator_files,
    save_config,
    preview_playlist,
    start_supervisor,
    start_watchdog,
    videos_are_ready,
)

UI_DIR = BUNDLE / "web" / "dist"
HOST = "127.0.0.1"
PORT = 17824
VIDEO_FILTER = "*.mp4;*.mkv;*.mov;*.webm;*.avi;*.m4v;*.flv;*.ts;*.wmv;*.mpeg;*.mpg"
SERVER: ThreadingHTTPServer | None = None
WINDOW = None


class WindowControls:
    def __init__(self) -> None:
        self._maximized = False

    def minimize(self) -> None:
        if WINDOW is not None:
            WINDOW.minimize()

    def toggle_maximize(self) -> bool:
        if WINDOW is None:
            return False
        if self._maximized:
            WINDOW.restore()
            self._maximized = False
        else:
            WINDOW.maximize()
            self._maximized = True
        return self._maximized

    def close(self) -> None:
        if WINDOW is not None:
            WINDOW.destroy()


def ui_phase(status: dict, running: bool) -> str:
    state = str(status.get("state") or "idle").lower()
    if state == "error":
        return "ERROR"
    if state == "stopping":
        return "STOPPING"
    if not running:
        return "OFF"
    mapping = {
        "preparing": "PREPARING",
        "downloading": "DOWNLOADING",
        "normalizing": "NORMALIZING",
        "live": "LIVE",
        "reconnecting": "RECONNECTING",
        "stopping": "STOPPING",
        "idle": "STARTING",
    }
    return mapping.get(state, "STARTING")


def status_payload() -> dict:
    status = read_status()
    running = is_live_running()
    return {
        "running": running,
        "phase": ui_phase(status, running),
        "message": str(status.get("message") or ""),
        "now_playing": str(status.get("now_playing") or ""),
        "index": int(status.get("index") or 0),
        "total": int(status.get("total") or 0),
        "uptime_sec": int(status.get("uptime_sec") or 0),
        "error": str(status.get("error") or ""),
        "prepared": videos_are_ready(),
    }


def public_config() -> dict:
    cfg = load_config()
    resolution = str(cfg.get("resolution") or "1080p")
    if resolution not in {"1080p", "720p", "480p"}:
        resolution = "1080p"
    return {
        "title": str(cfg.get("title") or "24/7 Live"),
        "description": str(cfg.get("description") or ""),
        "playlist": str(cfg.get("playlist") or ""),
        "stream_key": "",
        "has_stream_key": bool(extract_stream_key(str(cfg.get("stream_key") or ""))),
        "stream_key_masked": mask_key(str(cfg.get("stream_key") or "")),
        "resolution": resolution,
        "video_dir": str(cfg.get("video_dir") or ""),
        "ffmpeg": bool(find_ffmpeg()),
        "version": APP_VERSION,
        "status": status_payload(),
    }


def apply_form(data: dict) -> dict:
    cfg = load_config()
    if "playlist" in data:
        cfg["playlist"] = str(data.get("playlist") or "").strip()
    if "stream_key" in data:
        incoming = extract_stream_key(str(data.get("stream_key") or ""))
        if incoming:
            cfg["stream_key"] = incoming
    if "title" in data:
        cfg["title"] = str(data.get("title") or "").strip()[:100] or "24/7 Live"
    if "description" in data:
        cfg["description"] = str(data.get("description") or "").strip()[:5000]
    if "resolution" in data:
        resolution = str(data.get("resolution") or "1080p")
        cfg["resolution"] = resolution if resolution in {"1080p", "720p", "480p"} else "1080p"
    if "video_dir" in data:
        cfg["video_dir"] = str(data.get("video_dir") or "").strip().strip('"')
    save_config(cfg)
    return load_config()


def powershell_dialog(script: str) -> str:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    return (result.stdout or "").strip()


def browse_folder(purpose: str = "source") -> dict:
    description = (
        "Choose the folder where playlist videos are downloaded and played from"
        if purpose == "download"
        else "Choose a folder of videos"
    )
    path = powershell_dialog(
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
        f"$d.Description = '{description}'; "
        "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $d.SelectedPath }"
    )
    return {"path": path, "count": 1 if path else 0}


def browse_files() -> dict:
    raw = powershell_dialog(
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$d = New-Object System.Windows.Forms.OpenFileDialog; "
        "$d.Multiselect = $true; "
        "$d.Title = 'Choose videos'; "
        f"$d.Filter = 'Video files|{VIDEO_FILTER}|All files|*.*'; "
        "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $d.FileNames -join \"`n\" }"
    )
    paths = [line.strip() for line in raw.splitlines() if line.strip()]
    return {"path": "\n".join(paths), "count": len(paths)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, _format: str, *_args) -> None:
        return

    def _local_request(self) -> bool:
        host = (self.headers.get("Host") or "").split("%")[0].strip().lower()
        if host not in {f"{HOST}:{PORT}", f"localhost:{PORT}"}:
            self._send(403, {"error": "Forbidden"})
            return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin and origin not in {f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"}:
            self._send(403, {"error": "Forbidden"})
            return False
        return True

    def _send(self, code: int, payload: dict | None = None, body: bytes | None = None, content_type: str = "application/json") -> None:
        data = body if body is not None else json.dumps(payload or {}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def do_GET(self) -> None:
        if not self._local_request():
            return
        path = urlparse(self.path).path
        if path == "/api/bootstrap":
            self._send(200, public_config())
            return
        if path == "/api/status":
            self._send(200, status_payload())
            return
        if path == "/api/update":
            self._send(200, check_for_update())
            return
        self._serve_ui(path)

    def do_POST(self) -> None:
        if not self._local_request():
            return
        path = urlparse(self.path).path
        data = self._read_json()
        try:
            if path == "/api/config":
                apply_form(data)
                self._send(200, {"ok": True})
                return
            if path == "/api/prepare":
                cfg = apply_form(data)
                if not str(cfg.get("playlist") or "").strip():
                    self._send(400, {"error": "Paste a YouTube playlist or choose video files."})
                    return
                if not find_ffmpeg():
                    self._send(400, {"error": "FFmpeg was not found. Reinstall 24/7 Live Creator."})
                    return
                try:
                    ensure_video_library(cfg)
                except OSError:
                    self._send(400, {"error": "The video folder cannot be used. Choose another folder."})
                    return
                if is_live_running():
                    self._send(409, {"error": "Videos are already being prepared or the live is running."})
                    return
                start_supervisor(prepare_only=True)
                self._send(200, status_payload())
                return
            if path == "/api/start":
                cfg = apply_form(data)
                if not str(cfg.get("playlist") or "").strip():
                    self._send(400, {"error": "Paste a YouTube playlist or choose video files."})
                    return
                if not extract_stream_key(str(cfg.get("stream_key") or "")):
                    self._send(400, {"error": "Paste your YouTube stream key."})
                    return
                if not find_ffmpeg():
                    self._send(400, {"error": "FFmpeg was not found. Reinstall 24/7 Live Creator."})
                    return
                try:
                    ensure_video_library(cfg)
                except OSError:
                    self._send(400, {"error": "The video folder cannot be used. Choose another folder."})
                    return
                if is_live_running():
                    self._send(409, {"error": "The 24/7 live is already running."})
                    return
                if not videos_are_ready(cfg):
                    self._send(400, {"error": "Prepare videos first. Press PREPARE VIDEOS."})
                    return
                start_supervisor()
                self._send(200, status_payload())
                return
            if path == "/api/stop":
                request_stop()
                payload = status_payload()
                payload["phase"] = "STOPPED"
                payload["message"] = "Live is off."
                self._send(200, payload)
                return
            if path == "/api/reset":
                deleted = reset_creator_files()
                cfg = public_config()
                cfg["deleted"] = deleted
                self._send(200, cfg)
                return
            if path == "/api/browse-folder":
                self._send(200, browse_folder(str(data.get("purpose") or "source")))
                return
            if path == "/api/preview":
                playlist = str(data.get("playlist") or "").strip()
                self._send(200, preview_playlist(playlist))
                return
            if path == "/api/download-update":
                try:
                    ensure_video_library()
                    self._send(200, download_update_installer())
                except (OSError, RuntimeError) as exc:
                    self._send(400, {"error": str(exc) or "Could not download the update installer."})
                return
            if path == "/api/run-update" or path == "/api/install-update":
                try:
                    self._send(200, install_downloaded_update(str(data.get("path") or "")))
                except RuntimeError as exc:
                    self._send(400, {"error": str(exc)})
                return
            if path == "/api/open-folder":
                try:
                    library = open_video_library()
                except OSError:
                    self._send(400, {"error": "The video folder cannot be opened. Choose another folder."})
                    return
                self._send(200, {"ok": True, "path": str(library)})
                return
            if path == "/api/browse-files":
                self._send(200, browse_files())
                return
            if path == "/api/shutdown":
                self._send(200, {"ok": True})
                threading.Thread(target=shutdown_server, daemon=True).start()
                return
            self._send(404, {"error": "Not found"})
        except Exception as exc:
            self._send(500, {"error": str(exc) or exc.__class__.__name__})

    def _serve_ui(self, path: str) -> None:
        if not UI_DIR.exists():
            self._send(500, {"error": "The new UI is not built yet."})
            return
        relative = "index.html" if path in {"", "/"} else path.lstrip("/")
        target = (UI_DIR / relative).resolve()
        if UI_DIR.resolve() not in target.parents and target != UI_DIR.resolve():
            self._send(403, {"error": "Forbidden"})
            return
        if not target.is_file():
            target = UI_DIR / "index.html"
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self._send(200, body=target.read_bytes(), content_type=content_type)


def shutdown_server() -> None:
    time.sleep(0.15)
    if SERVER is not None:
        SERVER.shutdown()


def port_open() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=0.3):
            return True
    except OSError:
        return False


def server_running() -> bool:
    if not port_open():
        return False
    try:
        with urllib.request.urlopen(f"http://{HOST}:{PORT}/api/status", timeout=1.0) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def open_window() -> None:
    global WINDOW
    url = f"http://{HOST}:{PORT}/"
    try:
        import webview
    except ImportError:
        alert("The app window engine is missing. Reinstall 24/7 Live Creator.")
        return
    controls = WindowControls()
    WINDOW = webview.create_window(
        "24/7 Live Creator",
        url,
        js_api=controls,
        width=920,
        height=980,
        min_size=(760, 780),
        frameless=True,
        easy_drag=False,
        background_color="#100f0d",
        text_select=True,
    )
    icon = next(
        (
            path
            for path in (
                BUNDLE / "app.ico",
                ROOT / "app.ico",
                ROOT / "assets" / "app.ico",
            )
            if path.exists()
        ),
        None,
    )
    webview.start(gui="edgechromium", icon=str(icon) if icon else None)


def alert(message: str) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "24/7 Live Creator", 0x10)
    except Exception:
        print(message)


def log_app_error(message: str) -> None:
    try:
        from engine import LOGS, ensure_dirs, utc_now

        ensure_dirs()
        with (LOGS / "app.log").open("a", encoding="utf-8") as handle:
            handle.write(f"[{utc_now()}] {message}\n")
    except Exception:
        pass


def bind_server() -> ThreadingHTTPServer:
    last_error: OSError | None = None
    for _ in range(10):
        try:
            return ThreadingHTTPServer((HOST, PORT), Handler)
        except OSError as exc:
            last_error = exc
            time.sleep(0.4)
    raise OSError(str(last_error) if last_error else "The app window could not start.")


def main(open_ui: bool = True) -> None:
    global SERVER
    try:
        from engine import cleanup_legacy_watchdogs, redact_log_files

        redact_log_files()
        cleanup_legacy_watchdogs()
        start_watchdog()
    except Exception:
        pass
    if server_running():
        if open_ui:
            open_window()
        return
    if not UI_DIR.exists():
        alert("The app window files are missing. Reinstall 24/7 Live Creator.")
        return
    try:
        SERVER = bind_server()
    except OSError as exc:
        log_app_error(f"UI server failed: {exc}")
        alert("24/7 Live Creator could not open. Close any leftover copy and try again.")
        return
    thread = threading.Thread(target=SERVER.serve_forever, daemon=True)
    thread.start()
    if open_ui:
        open_window()
        shutdown_server()
        return
    try:
        while thread.is_alive():
            time.sleep(0.4)
    except KeyboardInterrupt:
        shutdown_server()


if __name__ == "__main__":
    main()
