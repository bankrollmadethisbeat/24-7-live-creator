"""24/7 Live Creator engine: playlist in, looping YouTube live out."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_root() -> Path:
    if frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundle_root() -> Path:
    if frozen():
        return Path(getattr(sys, "_MEIPASS", install_root()))
    return install_root()


ROOT = install_root()
BUNDLE = bundle_root()
DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LiveCreator"
LEGACY_DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "DreCashLive"
CACHE = DATA / "cache"
READY = DATA / "ready"
LOGS = DATA / "logs"
STATUS_PATH = DATA / "status.json"
STOP_FLAG = DATA / "stop.flag"
WANTED_FLAG = DATA / "wanted.flag"
ENGINE_PID = DATA / "engine.pid"
FFMPEG_PID = DATA / "ffmpeg.pid"
SUPERVISOR_PID = DATA / "supervisor.pid"
WATCHDOG_PID = DATA / "watchdog.pid"
CHILD_PID = DATA / "child.pid"
START_LOCK = DATA / "start.lock"
CONFIG_PATH = DATA / "config.json"
LEGACY_CONFIG = ROOT / "config.json"
EXAMPLE_CONFIG = BUNDLE / "config.example.json"
WATCHDOG_TASK = "LiveCreatorWatchdog"

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".flv", ".ts", ".wmv", ".mpeg", ".mpg"}
LIST_EXTS = {".txt", ".m3u", ".m3u8"}
FORMAT_LEFTOVER_RE = re.compile(r"\.f\d+\.", re.I)
YOUTUBE_CLIENTS = ("web_embedded", "mweb")
DOWNLOAD_WORKERS = 3
DOWNLOAD_FRAGMENTS = 8
CHILD_LOCK = threading.Lock()
ACTIVE_CHILDREN: set[int] = set()
YOUTUBE_RE = re.compile(
    r"(https?://)?(www\.)?(youtube\.com|youtu\.be|music\.youtube\.com|m\.youtube\.com)/",
    re.I,
)

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200

RESOLUTIONS = {
    "1080p": {"w": 1920, "h": 1080, "bitrate": "10000k", "maxrate": "10000k", "bufsize": "20000k"},
    "720p": {"w": 1280, "h": 720, "bitrate": "6500k", "maxrate": "6500k", "bufsize": "13000k"},
    "480p": {"w": 854, "h": 480, "bitrate": "2500k", "maxrate": "2500k", "bufsize": "5000k"},
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def helper_names() -> tuple[str, ...]:
    names = ["python.exe", "pythonw.exe", "livecreator.exe"]
    if frozen():
        names.append(Path(sys.executable).name.lower())
    return tuple(dict.fromkeys(names))


def ensure_dirs() -> None:
    for path in (DATA, CACHE, READY, LOGS):
        path.mkdir(parents=True, exist_ok=True)


def default_video_dir() -> Path:
    return Path.home() / "Videos" / "24-7 Live Creator"


def default_config() -> dict:
    return {
        "stream_key": "",
        "rtmp_url": "rtmps://a.rtmps.youtube.com:443/live2",
        "playlist": "",
        "title": "24/7 Live",
        "description": "24/7 live. The playlist loops until the stream is stopped.",
        "resolution": "1080p",
        "fps": 30,
        "prevent_sleep": True,
        "video_dir": str(default_video_dir()),
    }


def video_library(cfg: dict | None = None) -> Path:
    cfg = cfg or load_config()
    raw = str(cfg.get("video_dir") or "").strip().strip('"')
    path = Path(raw).expanduser() if raw else default_video_dir()
    if not path.is_absolute():
        path = Path.home() / path
    try:
        return path.resolve()
    except OSError:
        return path


def download_root(cfg: dict | None = None) -> Path:
    return video_library(cfg) / "downloads"


def ready_root(cfg: dict | None = None) -> Path:
    return video_library(cfg) / "ready"


def ensure_video_library(cfg: dict | None = None) -> Path:
    root = video_library(cfg)
    if root.exists() and not root.is_dir():
        raise OSError(f"Video folder is not a folder: {root}")
    for path in (root, download_root(cfg), ready_root(cfg)):
        path.mkdir(parents=True, exist_ok=True)
    probe = root / ".write_test"
    probe.write_text("ok", encoding="utf-8")
    probe.unlink()
    return root


def open_video_library(cfg: dict | None = None) -> Path:
    library = ensure_video_library(cfg)
    os.startfile(str(library))
    return library


def lock_config_permissions() -> None:
    if not CONFIG_PATH.exists():
        return
    user = os.environ.get("USERNAME") or os.getlogin()
    subprocess.run(
        ["icacls", str(CONFIG_PATH), "/inheritance:r", "/grant:r", f"{user}:F"],
        capture_output=True,
        creationflags=CREATE_NO_WINDOW,
    )


def migrate_config() -> None:
    ensure_dirs()
    legacy_config = LEGACY_DATA / "config.json"
    if not CONFIG_PATH.exists() and legacy_config.exists():
        try:
            CONFIG_PATH.write_text(legacy_config.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass
    if not CONFIG_PATH.exists() and LEGACY_CONFIG.exists():
        try:
            CONFIG_PATH.write_text(LEGACY_CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass
    if CONFIG_PATH.exists():
        lock_config_permissions()
    if LEGACY_CONFIG.exists():
        try:
            LEGACY_CONFIG.unlink()
        except OSError:
            try:
                LEGACY_CONFIG.write_text(json.dumps(default_config(), indent=2), encoding="utf-8")
            except OSError:
                pass


def load_config() -> dict:
    migrate_config()
    cfg = default_config()
    source = CONFIG_PATH if CONFIG_PATH.exists() else EXAMPLE_CONFIG
    if source.exists():
        try:
            loaded = json.loads(source.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    if str(cfg.get("title") or "").strip() in {"", "DRE CASH LIVE", "Dre Cash Live", "DreCash Live"}:
        cfg["title"] = "24/7 Live"
    if not str(cfg.get("video_dir") or "").strip():
        cfg["video_dir"] = str(default_video_dir())
    return cfg


def save_config(cfg: dict) -> None:
    migrate_config()
    clean = default_config()
    clean.update(cfg)
    clean["stream_key"] = extract_stream_key(str(clean.get("stream_key", "")))
    clean["title"] = str(clean.get("title") or "").strip()[:100] or "24/7 Live"
    clean["description"] = str(clean.get("description") or "").strip()[:5000]
    clean["video_dir"] = str(video_library(clean))
    CONFIG_PATH.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    lock_config_permissions()


def extract_stream_key(value: str) -> str:
    text = (value or "").strip().strip('"').strip("'")
    if not text:
        return ""
    if "://" in text:
        text = text.rstrip("/")
        text = text.split("/")[-1]
    return text.strip()


def mask_key(key: str) -> str:
    key = extract_stream_key(key)
    if len(key) < 8:
        return "****" if key else ""
    return key[:4] + "..." + key[-4:]


def python_exe() -> str:
    if frozen():
        return str(Path(sys.executable).resolve())
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        sibling = exe.with_name("python.exe")
        if sibling.exists():
            return str(sibling)
    return str(exe)


def launch_command(mode: str) -> list[str]:
    if frozen():
        return [python_exe(), f"--{mode}"]
    script = {
        "engine": "engine.py",
        "supervisor": "supervisor.py",
        "watchdog": "watchdog.py",
    }[mode]
    runner = pythonw_exe() if mode in {"supervisor", "watchdog"} else python_exe()
    return [runner, str(Path(__file__).resolve().parent / script)]


def tool_env() -> dict[str, str]:
    env = os.environ.copy()
    extras = []
    for folder in (ROOT / "tools" / "node", ROOT / "tools" / "ffmpeg" / "bin"):
        if folder.exists():
            extras.append(str(folder))
    if extras:
        env["PATH"] = os.pathsep.join(extras + [env.get("PATH", "")])
    return env


def find_ffmpeg() -> Path | None:
    for bundled in (
        ROOT / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe",
        ROOT / "ffmpeg" / "ffmpeg.exe",
        BUNDLE / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe",
    ):
        if bundled.exists():
            return bundled
    which = shutil.which("ffmpeg")
    if which:
        return Path(which)
    return None


def find_ffprobe() -> Path | None:
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        probe = ffmpeg.with_name("ffprobe.exe")
        if probe.exists():
            return probe
    which = shutil.which("ffprobe")
    return Path(which) if which else None


def write_status(**fields) -> None:
    ensure_dirs()
    current = read_status()
    current.update(fields)
    current["updated_at"] = utc_now()
    tmp = STATUS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
    tmp.replace(STATUS_PATH)


def read_status() -> dict:
    if not STATUS_PATH.exists():
        return {
            "state": "idle",
            "message": "Ready",
            "now_playing": "",
            "index": 0,
            "total": 0,
            "error": "",
        }
    try:
        data = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"state": "idle", "message": "Ready"}
    except (OSError, json.JSONDecodeError):
        return {"state": "idle", "message": "Ready"}


def log_line(message: str) -> None:
    ensure_dirs()
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    log_path = LOGS / "live.log"
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    write_status(last_log=line)


def process_image(pid: int) -> str:
    result = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=CREATE_NO_WINDOW,
    )
    line = (result.stdout or "").strip().splitlines()
    if not line or "No tasks" in line[0] or "INFO:" in line[0]:
        return ""
    parts = [part.strip().strip('"') for part in line[0].split(",")]
    return parts[0].lower() if parts else ""


def process_alive(pid, names: tuple[str, ...] | None = None) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    image = process_image(pid)
    if not image:
        return False
    if names:
        return image in {name.lower() for name in names}
    return True


def read_pid(path: Path) -> int | None:
    pids = read_pids(path)
    return pids[0] if pids else None


def read_pids(path: Path) -> list[int]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    pids = []
    for line in text.splitlines():
        try:
            pid = int(line.strip())
        except ValueError:
            continue
        if pid > 0:
            pids.append(pid)
    return pids


def track_child(pid: int) -> None:
    ensure_dirs()
    with CHILD_LOCK:
        ACTIVE_CHILDREN.add(int(pid))
        CHILD_PID.write_text("\n".join(str(item) for item in sorted(ACTIVE_CHILDREN)) + "\n", encoding="utf-8")


def untrack_child(pid: int) -> None:
    with CHILD_LOCK:
        ACTIVE_CHILDREN.discard(int(pid))
        if ACTIVE_CHILDREN:
            CHILD_PID.write_text("\n".join(str(item) for item in sorted(ACTIVE_CHILDREN)) + "\n", encoding="utf-8")
            return
    clear_pid(CHILD_PID)


def write_pid(path: Path, pid: int) -> None:
    ensure_dirs()
    path.write_text(str(pid), encoding="utf-8")


def clear_pid(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def kill_pid(pid, tree: bool = True, names: tuple[str, ...] | None = None) -> None:
    if not process_alive(pid, names):
        return
    args = ["taskkill", "/PID", str(int(pid)), "/F"]
    if tree:
        args.insert(1, "/T")
    subprocess.run(args, capture_output=True, creationflags=CREATE_NO_WINDOW)


def stop_requested() -> bool:
    return STOP_FLAG.exists()


def live_wanted() -> bool:
    return WANTED_FLAG.exists()


def set_wanted(enabled: bool) -> None:
    ensure_dirs()
    if enabled:
        WANTED_FLAG.write_text("1", encoding="utf-8")
        return
    try:
        WANTED_FLAG.unlink()
    except OSError:
        pass


def request_stop() -> None:
    ensure_dirs()
    set_wanted(False)
    STOP_FLAG.write_text("stop", encoding="utf-8")
    write_status(state="stopping", message="Stopping live...")
    python_names = helper_names()
    targets = (
        (FFMPEG_PID, ("ffmpeg.exe",)),
        (ENGINE_PID, python_names),
        (SUPERVISOR_PID, python_names),
    )
    child_names = ("ffmpeg.exe", "yt-dlp.exe", *python_names)
    for pid in read_pids(CHILD_PID):
        kill_pid(pid, tree=True, names=child_names)
    clear_pid(CHILD_PID)
    with CHILD_LOCK:
        ACTIVE_CHILDREN.clear()
    for path, names in targets:
        pid = read_pid(path)
        if pid:
            kill_pid(pid, tree=True, names=names)
        clear_pid(path)
    write_status(
        state="idle",
        message="Live stopped",
        now_playing="",
        error="",
        live_since="",
    )
    log_line("Stop requested. Live is off.")


def clear_stop_flag() -> None:
    try:
        STOP_FLAG.unlink()
    except OSError:
        pass


def is_live_running() -> bool:
    python_names = helper_names()
    return process_alive(read_pid(SUPERVISOR_PID), python_names) or process_alive(
        read_pid(ENGINE_PID), python_names
    )


def wait_until_stopped(timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not is_live_running() and not process_alive(read_pid(FFMPEG_PID), ("ffmpeg.exe",)):
            return True
        time.sleep(0.25)
    return not is_live_running() and not process_alive(read_pid(FFMPEG_PID), ("ffmpeg.exe",))


def _count_files(path: Path) -> int:
    if path.is_file():
        return 1
    if not path.is_dir():
        return 0
    return sum(1 for child in path.rglob("*") if child.is_file())


def _remove_path(path: Path, required: bool = True) -> int:
    count = _count_files(path)
    last_error: OSError | None = None
    for _ in range(8):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
            return count
        except OSError as exc:
            last_error = exc
            time.sleep(0.35)
    if last_error and required:
        raise RuntimeError(f"Could not delete {path.name}: {last_error}") from last_error
    return 0


def _clear_logs() -> None:
    if not LOGS.exists():
        return
    for path in LOGS.iterdir():
        if not path.is_file():
            continue
        try:
            path.write_text("", encoding="utf-8")
        except OSError:
            try:
                path.unlink()
            except OSError:
                pass


def reset_creator_files() -> int:
    """Stop the live and delete downloaded, prepared, and leftover working files.

    Keeps the saved stream key and quality. Does not touch original local videos
    or the app install folder.
    """
    request_stop()
    if not wait_until_stopped():
        raise RuntimeError("The live is still stopping. Press STOP, then RESET again.")

    ensure_dirs()
    keep = {
        "config.json",
        "stop.flag",
        "wanted.flag",
        "engine.pid",
        "ffmpeg.pid",
        "supervisor.pid",
        "watchdog.pid",
        "child.pid",
        "start.lock",
        "logs",
    }
    deleted = 0
    for child in list(DATA.iterdir()):
        if child.name in keep:
            continue
        deleted += _remove_path(child, required=child.name in {"cache", "ready"})
    library = video_library()
    for child_name in ("downloads", "ready"):
        child = library / child_name
        if child.exists():
            deleted += _remove_path(child, required=True)
    _clear_logs()

    cfg = load_config()
    defaults = default_config()
    cfg["playlist"] = ""
    cfg["title"] = defaults["title"]
    cfg["description"] = defaults["description"]
    save_config(cfg)
    ensure_dirs()
    write_status(
        state="idle",
        message="Reset complete. Downloaded and prepared files were deleted.",
        now_playing="",
        error="",
        index=0,
        total=0,
        live_since="",
        uptime_sec=0,
    )
    log_line(f"Reset complete. Deleted {deleted} working file(s).")
    return deleted


def slug(text: str, limit: int = 60) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._")
    return (cleaned or "video")[:limit]


def playlist_id(text: str) -> str:
    return hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:12]


def is_youtube_url(value: str) -> bool:
    return bool(YOUTUBE_RE.search(value or ""))


def is_http_url(value: str) -> bool:
    parsed = urllib.parse.urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def is_complete_video_file(path: Path) -> bool:
    name = path.name.lower()
    if not path.is_file() or path.suffix.lower() not in VIDEO_EXTS:
        return False
    if name.endswith(".part") or ".part" in name or name.endswith(".ytdl"):
        return False
    if FORMAT_LEFTOVER_RE.search(path.name):
        return False
    return True


def collect_local_videos(folder: Path) -> list[Path]:
    try:
        ready_resolved = ready_root().resolve()
    except OSError:
        ready_resolved = ready_root()
    files = []
    for path in folder.rglob("*"):
        if not is_complete_video_file(path):
            continue
        try:
            resolved = path.resolve()
            if resolved == ready_resolved or ready_resolved in resolved.parents:
                continue
        except OSError:
            pass
        files.append(path)
    files.sort(key=lambda p: p.name.lower())
    return files


def file_has_audio(path: Path) -> bool:
    try:
        return media_info(path)["audio"] is not None
    except Exception:
        return False


def audio_max_volume(path: Path, start: float = 0.0) -> float | None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None
    cmd = [str(ffmpeg), "-hide_banner"]
    if start > 0:
        cmd += ["-ss", f"{start:.2f}"]
    cmd += [
        "-t",
        "12",
        "-i",
        str(path),
        "-af",
        "volumedetect",
        "-f",
        "null",
        "NUL",
    ]
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    match = re.search(r"max_volume:\s*(-?[\d.]+)\s*dB", result.stderr or "")
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def file_has_real_audio(path: Path) -> bool:
    if not file_has_audio(path):
        return False
    duration = 0.0
    try:
        duration = float(media_info(path).get("duration") or 0)
    except Exception:
        duration = 0.0
    starts = [0.0]
    if duration > 30:
        starts.append(max(duration * 0.45, 0.0))
    if duration > 50:
        starts.append(max(duration * 0.8, 0.0))
    peaks = []
    for start in starts:
        peak = audio_max_volume(path, start=start)
        if peak is None:
            continue
        peaks.append(peak)
    if not peaks:
        return True
    return max(peaks) > -70.0


def videos_with_audio(paths: list[Path]) -> list[Path]:
    kept = []
    for path in paths:
        if file_has_real_audio(path):
            kept.append(path)
        else:
            log_line(f"Skipping video with no audio: {path.name}")
    return kept


def require_audio(paths: list[Path]) -> list[Path]:
    missing = [path.name for path in paths if not file_has_real_audio(path)]
    if missing:
        preview = ", ".join(missing[:6])
        raise RuntimeError(f"These videos have no audio: {preview}")
    return paths


def purge_silent_videos(folder: Path) -> None:
    for path in collect_local_videos(folder):
        if not file_has_real_audio(path):
            log_line(f"Removing silent download: {path.name}")
            try:
                path.unlink()
            except OSError:
                pass


def find_node() -> Path | None:
    bundled = ROOT / "tools" / "node" / "node.exe"
    if bundled.exists():
        return bundled
    which = shutil.which("node")
    return Path(which) if which else None


def yt_dlp_js_args() -> list[str]:
    if find_node():
        return ["--js-runtimes", "node"]
    if shutil.which("deno"):
        return ["--js-runtimes", "deno"]
    return []


def yt_dlp_command(extra: list[str]) -> list[str]:
    if frozen():
        cmd = [python_exe(), "--yt-dlp"]
    else:
        cmd = [python_exe(), "-m", "yt_dlp"]
    cmd.extend(yt_dlp_js_args())
    cmd.extend(extra)
    return cmd


def cookies_file() -> Path | None:
    for path in (DATA / "cookies.txt", ROOT / "cookies.txt"):
        if path.exists():
            return path
    return None


def parse_list_file(path: Path) -> list[str]:
    lines = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    return lines


def split_playlist_input(text: str) -> list[str]:
    items = []
    for raw in (text or "").replace("\r", "\n").split("\n"):
        line = raw.strip().strip('"')
        if line:
            items.append(line)
    return items


def run_checked(cmd: list[str], log_name: str, timeout: int | None = None) -> subprocess.CompletedProcess:
    ensure_dirs()
    log_path = LOGS / log_name
    with log_path.open("a", encoding="utf-8", errors="ignore") as log:
        log.write("\n$ " + " ".join(cmd) + "\n")
        log.flush()
        return subprocess.run(
            cmd,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )


def probe_json(path: Path) -> dict:
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise RuntimeError("ffprobe was not found. Reinstall 24/7 Live Creator.")
    result = subprocess.run(
        [
            str(ffprobe),
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Could not read video: {path.name}")
    return json.loads(result.stdout or "{}")


def media_info(path: Path) -> dict:
    data = probe_json(path)
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = 0.0
    try:
        duration = float((data.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0 and video:
        try:
            duration = float(video.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
    return {"video": video, "audio": audio, "duration": duration}


def list_youtube_entries(url: str) -> list[dict]:
    last_error = "Could not read that YouTube link."
    for client in YOUTUBE_CLIENTS:
        cmd = yt_dlp_command(
            [
                "--flat-playlist",
                "--yes-playlist",
                "--extractor-args",
                f"youtube:player_client={client}",
                "--print",
                "%(id)s\t%(title)s",
                url,
            ]
        )
        cookies = cookies_file()
        if cookies:
            cmd.extend(["--cookies", str(cookies)])
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=120,
                creationflags=CREATE_NO_WINDOW,
                env=tool_env(),
            )
        except subprocess.TimeoutExpired:
            last_error = "Playlist lookup timed out. Check the link and try again."
            continue
        entries = []
        seen = set()
        for line in (result.stdout or "").splitlines():
            raw = line.strip()
            if not raw:
                continue
            video_id, _, title = raw.partition("\t")
            video_id = video_id.strip()
            title = (title or "").strip()
            if not video_id or video_id in seen:
                continue
            seen.add(video_id)
            entries.append({"id": video_id, "title": title if title and title.upper() != "NA" else video_id})
        if entries:
            return entries
        err = (result.stderr or "").strip().splitlines()
        if err:
            last_error = err[-1][:180]
    lowered = last_error.lower()
    if any(token in lowered for token in ("400", "404", "unavailable", "does not exist", "private", "not found")):
        raise RuntimeError("That YouTube link could not be read. Check the playlist or video URL.")
    raise RuntimeError(last_error if last_error else "Could not read that YouTube link.")


def preview_playlist(playlist_text: str) -> dict:
    items = split_playlist_input(playlist_text)
    if not items:
        return {"ok": False, "count": 0, "videos": [], "error": "Paste a YouTube playlist, a folder of videos, or video files."}
    videos: list[str] = []
    try:
        for item in items:
            path = Path(item)
            if path.exists() and path.is_dir():
                found = collect_local_videos(path)
                if not found:
                    raise RuntimeError(f"No video files found in folder: {path}")
                videos.extend(video.stem for video in found)
                continue
            if path.exists() and path.is_file():
                if path.suffix.lower() in VIDEO_EXTS:
                    videos.append(path.stem)
                    continue
                if path.suffix.lower() in LIST_EXTS:
                    nested = preview_playlist("\n".join(parse_list_file(path)))
                    if not nested.get("ok"):
                        raise RuntimeError(str(nested.get("error") or "Could not read that list file."))
                    videos.extend(nested.get("videos") or [])
                    continue
                raise RuntimeError(f"Unsupported file: {path.name}")
            if is_youtube_url(item) or is_http_url(item):
                videos.extend(entry["title"] for entry in list_youtube_entries(item))
                continue
            raise RuntimeError(f"Could not find playlist or video: {item}")
    except RuntimeError as exc:
        return {"ok": False, "count": len(videos), "videos": videos, "error": str(exc)}
    if not videos:
        return {"ok": False, "count": 0, "videos": [], "error": "No videos found in that source."}
    return {"ok": True, "count": len(videos), "videos": videos, "error": ""}


def list_youtube_ids(url: str) -> list[str]:
    try:
        return [str(entry.get("id") or "") for entry in list_youtube_entries(url) if entry.get("id")]
    except RuntimeError:
        return []


def download_height(cfg: dict | None = None) -> int:
    cfg = cfg or load_config()
    return {"1080p": 1080, "720p": 720, "480p": 480}.get(str(cfg.get("resolution") or "1080p"), 1080)


def download_format(cfg: dict | None = None) -> str:
    height = download_height(cfg)
    return (
        f"best[height<={height}][protocol^=m3u8][acodec!=none][vcodec!=none]/"
        f"best[height<={height}][acodec!=none][vcodec!=none]/"
        f"bv*[height<={height}]+ba/"
        "best[acodec!=none][vcodec!=none]/bv*+ba/b"
    )


def run_yt_dlp(url: str, dest_dir: Path, client: str, outtmpl: str | None = None) -> int:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg was not found. Reinstall 24/7 Live Creator.")
    template = outtmpl or str(dest_dir / "%(playlist_index)03d - %(id)s - %(title).70B.%(ext)s")
    cmd = yt_dlp_command(
        [
            "--yes-playlist",
            "--no-mtime",
            "--newline",
            "--restrict-filenames",
            "--windows-filenames",
            "--no-overwrites",
            "--ignore-errors",
            "--retries",
            "15",
            "--fragment-retries",
            "15",
            "--concurrent-fragments",
            str(DOWNLOAD_FRAGMENTS),
            "--ffmpeg-location",
            str(ffmpeg.parent),
            "--extractor-args",
            f"youtube:player_client={client}",
            "-f",
            download_format(),
            "--merge-output-format",
            "mp4",
            "-o",
            template,
            url,
        ]
    )
    cookies = cookies_file()
    if cookies:
        cmd.extend(["--cookies", str(cookies)])
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=CREATE_NO_WINDOW,
        env=tool_env(),
    )
    track_child(proc.pid)
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            if stop_requested():
                kill_pid(proc.pid, tree=True, names=("yt-dlp.exe", *helper_names()))
                raise RuntimeError("Stopped")
            text = line.strip()
            if not text:
                continue
            if "[download]" in text or "Destination" in text or "Merging" in text:
                write_status(state="downloading", message=text[:180])
            log_path = LOGS / "download.log"
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(text + "\n")
        return proc.wait()
    finally:
        untrack_child(proc.pid)


def video_files_for_id(dest_dir: Path, video_id: str) -> list[Path]:
    return [path for path in videos_with_audio(collect_local_videos(dest_dir)) if video_id in path.name]


def ordered_playlist_files(dest_dir: Path, video_ids: list[str]) -> list[Path]:
    files = []
    for video_id in video_ids:
        matches = video_files_for_id(dest_dir, video_id)
        if matches:
            files.append(sorted(matches, key=lambda path: path.name.lower())[0])
    return files


def missing_playlist_ids(dest_dir: Path, video_ids: list[str]) -> list[str]:
    return [video_id for video_id in video_ids if not video_files_for_id(dest_dir, video_id)]


def download_one_id(video_id: str, dest_dir: Path, index: int) -> None:
    if video_files_for_id(dest_dir, video_id):
        return
    outtmpl = str(dest_dir / f"{index:03d} - {video_id} - %(title).70B.%(ext)s")
    for attempt in range(3):
        for client in YOUTUBE_CLIENTS:
            if stop_requested():
                raise RuntimeError("Stopped")
            run_yt_dlp(f"https://www.youtube.com/watch?v={video_id}", dest_dir, client, outtmpl)
            if video_files_for_id(dest_dir, video_id):
                return
        log_line(f"Retrying video {video_id} with audio ({attempt + 1}/3).")
    raise RuntimeError(f"Could not download video {video_id} with audio.")


def download_ids_parallel(video_ids: list[str], dest_dir: Path) -> None:
    pending = [(index, video_id) for index, video_id in enumerate(video_ids, start=1) if not video_files_for_id(dest_dir, video_id)]
    if not pending:
        return
    workers = min(DOWNLOAD_WORKERS, len(pending))
    log_line(f"Downloading {len(pending)} video(s) with {workers} at a time.")
    write_status(
        state="downloading",
        message=f"Downloading {len(pending)} videos, {workers} at a time...",
        index=0,
        total=len(video_ids),
    )
    done = len(video_ids) - len(pending)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(download_one_id, video_id, dest_dir, index) for index, video_id in pending]
        for future in as_completed(futures):
            if stop_requested():
                raise RuntimeError("Stopped")
            try:
                future.result()
            except RuntimeError as exc:
                if str(exc) == "Stopped" or stop_requested():
                    raise
                log_line(str(exc))
            done = len(video_ids) - len(missing_playlist_ids(dest_dir, video_ids))
            write_status(
                state="downloading",
                message=f"Downloaded {done}/{len(video_ids)} videos with audio.",
                index=done,
                total=len(video_ids),
            )


def download_missing_ids(video_ids: list[str], dest_dir: Path) -> None:
    for video_id in video_ids:
        if stop_requested():
            raise RuntimeError("Stopped")
        if video_files_for_id(dest_dir, video_id):
            continue
        log_line(f"Re-downloading video with audio: {video_id}")
        write_status(state="downloading", message=f"Downloading audio for {video_id}...")
        try:
            download_one_id(video_id, dest_dir, video_ids.index(video_id) + 1)
        except RuntimeError as exc:
            if str(exc) == "Stopped" or stop_requested():
                raise
            log_line(str(exc))


def download_url(url: str, dest_dir: Path) -> list[Path]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    video_ids = list_youtube_ids(url) if is_youtube_url(url) else []
    expected = len(video_ids) if video_ids else 1
    purge_silent_videos(dest_dir)
    if video_ids and not missing_playlist_ids(dest_dir, video_ids):
        files = ordered_playlist_files(dest_dir, video_ids)
        log_line(f"Using {len(files)} saved video(s) with audio from {dest_dir}.")
        return require_audio(files)
    existing = videos_with_audio(collect_local_videos(dest_dir))
    if not video_ids and existing:
        log_line(f"Using {len(existing)} saved video(s) with audio from {dest_dir}.")
        return require_audio(existing)
    log_line(f"Downloading playlist: {url}")
    write_status(state="downloading", message=f"Downloading playlist videos with audio to {video_library()}...")
    last_code = 1
    if video_ids:
        try:
            download_ids_parallel(video_ids, dest_dir)
        except RuntimeError:
            if stop_requested():
                raise
            log_line("Parallel download missed videos. Falling back to playlist download.")
        purge_silent_videos(dest_dir)
        if not missing_playlist_ids(dest_dir, video_ids):
            return require_audio(ordered_playlist_files(dest_dir, video_ids))
    for client in YOUTUBE_CLIENTS:
        if stop_requested():
            raise RuntimeError("Stopped")
        log_line(f"Trying YouTube client: {client}")
        last_code = run_yt_dlp(url, dest_dir, client)
        purge_silent_videos(dest_dir)
        if video_ids and not missing_playlist_ids(dest_dir, video_ids):
            if last_code != 0:
                log_line(f"yt-dlp finished with code {last_code}; using {expected} video(s) with audio.")
            return require_audio(ordered_playlist_files(dest_dir, video_ids))
        files = videos_with_audio(collect_local_videos(dest_dir))
        if not video_ids and files:
            return require_audio(files)
        have = expected - len(missing_playlist_ids(dest_dir, video_ids)) if video_ids else len(files)
        log_line(f"Client {client} produced {have}/{expected} video(s) with audio.")
    if video_ids:
        for _ in range(3):
            missing = missing_playlist_ids(dest_dir, video_ids)
            if not missing:
                break
            download_missing_ids(video_ids, dest_dir)
            purge_silent_videos(dest_dir)
        files = ordered_playlist_files(dest_dir, video_ids)
        missing = missing_playlist_ids(dest_dir, video_ids)
        if missing:
            raise RuntimeError(
                f"Only {len(files)} of {expected} playlist videos downloaded with audio. Press GO LIVE 24/7 again."
            )
        return require_audio(files)
    files = videos_with_audio(collect_local_videos(dest_dir))
    if len(files) < expected:
        raise RuntimeError(
            f"Only {len(files)} of {expected} playlist videos downloaded with audio. Press GO LIVE 24/7 again."
        )
    return require_audio(files)


def resolve_playlist(playlist_text: str) -> list[Path]:
    items = split_playlist_input(playlist_text)
    if not items:
        raise RuntimeError("Paste a YouTube playlist, a folder of videos, or video files.")
    resolved: list[Path] = []
    ensure_video_library()
    cache_root = download_root() / playlist_id(playlist_text)
    cache_root.mkdir(parents=True, exist_ok=True)

    for item in items:
        if stop_requested():
            raise RuntimeError("Stopped")
        path = Path(item)
        if path.exists() and path.is_dir():
            videos = collect_local_videos(path)
            if not videos:
                raise RuntimeError(f"No video files found in folder: {path}")
            resolved.extend(require_audio(videos))
            continue
        if path.exists() and path.is_file():
            if path.suffix.lower() in VIDEO_EXTS:
                resolved.extend(require_audio([path]))
                continue
            if path.suffix.lower() in LIST_EXTS:
                nested = "\n".join(parse_list_file(path))
                resolved.extend(resolve_playlist(nested))
                continue
            raise RuntimeError(f"Unsupported file: {path.name}")
        if is_youtube_url(item) or is_http_url(item):
            dest = cache_root / slug(item, 40)
            resolved.extend(download_url(item, dest))
            continue
        raise RuntimeError(f"Could not find playlist or video: {item}")

    unique = []
    seen = set()
    for video in resolved:
        key = str(video.resolve()).lower()
        if key not in seen:
            unique.append(video)
            seen.add(key)
    if not unique:
        raise RuntimeError("Playlist is empty or the videos have no audio.")
    return require_audio(unique)


def ready_name(index: int, source: Path) -> str:
    return f"{index:03d}_{slug(source.stem)}.mp4"


def normalize_video(source: Path, dest: Path, cfg: dict) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg was not found. Reinstall 24/7 Live Creator.")
    preset = RESOLUTIONS.get(str(cfg.get("resolution") or "1080p"), RESOLUTIONS["1080p"])
    fps = int(cfg.get("fps") or 30)
    info = media_info(source)
    if info["audio"] is None:
        raise RuntimeError(f"Cannot prepare a silent video: {source.name}")
    vf = (
        f"scale={preset['w']}:{preset['h']}:force_original_aspect_ratio=decrease,"
        f"pad={preset['w']}:{preset['h']}:(ow-iw)/2:(oh-ih)/2,"
        f"fps={fps},format=yuv420p"
    )
    cmd = [str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    map_args = ["-map", "0:v:0", "-map", "0:a:0"]
    cmd += map_args + [
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        preset["bitrate"],
        "-maxrate",
        preset["maxrate"],
        "-bufsize",
        preset["bufsize"],
        "-g",
        str(fps * 2),
        "-keyint_min",
        str(fps * 2),
        "-sc_threshold",
        "0",
        "-af",
        "aresample=async=1:first_pts=0",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
    write_pid(CHILD_PID, proc.pid)
    try:
        while proc.poll() is None:
            if stop_requested():
                kill_pid(proc.pid, tree=True, names=("ffmpeg.exe",))
                raise RuntimeError("Stopped")
            time.sleep(0.4)
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to prepare video: {source.name}")
    finally:
        clear_pid(CHILD_PID)


def prepare_ready_files(sources: list[Path], cfg: dict, work_id: str) -> list[dict]:
    ready_dir = ready_root(cfg) / work_id
    ready_dir.mkdir(parents=True, exist_ok=True)
    prepared = []
    total = len(sources)
    for index, source in enumerate(sources, start=1):
        if stop_requested():
            raise RuntimeError("Stopped")
        dest = ready_dir / ready_name(index, source)
        write_status(
            state="normalizing",
            message=f"Preparing video {index}/{total}: {source.name}",
            index=index,
            total=total,
            now_playing=source.name,
        )
        log_line(f"Preparing {index}/{total}: {source}")
        needs_build = True
        if dest.exists() and dest.stat().st_mtime >= source.stat().st_mtime and dest.stat().st_size > 0:
            needs_build = False
            if not file_has_real_audio(dest):
                needs_build = True
        if needs_build:
            normalize_video(source, dest, cfg)
        info = media_info(dest)
        if info["audio"] is None or not file_has_real_audio(dest):
            raise RuntimeError(f"Prepared video has no audio: {dest.name}")
        prepared.append(
            {
                "path": dest,
                "title": source.stem,
                "duration": max(info["duration"], 0.1),
            }
        )
    return prepared


def write_concat_file(prepared: list[dict], work_id: str) -> Path:
    concat_path = ready_root() / work_id / "playlist.ffconcat"
    lines = ["ffconcat version 1.0"]
    for item in prepared:
        posix = item["path"].resolve().as_posix().replace("'", r"'\''")
        lines.append(f"file '{posix}'")
        lines.append(f"duration {item['duration']:.3f}")
    concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return concat_path


def rtmp_target(cfg: dict) -> str:
    key = extract_stream_key(str(cfg.get("stream_key") or ""))
    if not key:
        raise RuntimeError("Paste your YouTube stream key first.")
    base = str(cfg.get("rtmp_url") or "rtmps://a.rtmps.youtube.com:443/live2").rstrip("/")
    return f"{base}/{key}"


def now_playing_at(prepared: list[dict], elapsed: float) -> tuple[int, str]:
    total = sum(item["duration"] for item in prepared) or 1.0
    t = elapsed % total
    acc = 0.0
    for index, item in enumerate(prepared, start=1):
        acc += item["duration"]
        if t <= acc:
            return index, item["title"]
    last = prepared[-1]
    return len(prepared), last["title"]


def stream_loop(prepared: list[dict], concat_path: Path, cfg: dict, local_out: str | None = None) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg was not found. Reinstall 24/7 Live Creator.")
    output = local_out or rtmp_target(cfg)
    # Prepared files already share codec, size, fps, and audio format, so copy keeps CPU low.
    cmd = [
        str(ffmpeg),
        "-hide_banner",
        "-loglevel",
        "info",
        "-re",
        "-stream_loop",
        "-1",
        "-fflags",
        "+genpts",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c",
        "copy",
        "-bsf:a",
        "aac_adtstoasc",
        "-f",
        "flv",
        "-flvflags",
        "no_duration_filesize",
        output,
    ]
    write_status(
        state="live",
        message="LIVE 24/7 — looping playlist until you press STOP",
        live_since=utc_now(),
        total=len(prepared),
        error="",
    )
    log_line("Stream started. Looping until STOP.")
    backoff = 3
    while not stop_requested():
        log_path = LOGS / "ffmpeg-live.log"
        with log_path.open("a", encoding="utf-8", errors="ignore") as log:
            log.write("\n$ ffmpeg loop start\n")
            proc = subprocess.Popen(
                cmd,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW,
            )
        write_pid(FFMPEG_PID, proc.pid)
        started = time.time()
        while proc.poll() is None:
            if stop_requested():
                kill_pid(proc.pid, tree=True, names=("ffmpeg.exe",))
                break
            elapsed = time.time() - started
            index, title = now_playing_at(prepared, elapsed)
            write_status(
                state="live",
                message="LIVE 24/7 — looping playlist until you press STOP",
                now_playing=title,
                index=index,
                total=len(prepared),
                uptime_sec=int(elapsed),
            )
            time.sleep(1)
        exit_code = proc.returncode
        clear_pid(FFMPEG_PID)
        if stop_requested():
            break
        ran_for = time.time() - started
        log_line(f"Stream dropped after {int(ran_for)}s with FFmpeg code {exit_code}. Reconnecting...")
        write_status(state="reconnecting", message="Connection dropped. Reconnecting to YouTube...")
        if ran_for > 30:
            backoff = 3
        time.sleep(backoff)
        backoff = min(backoff * 2, 20)
    if FFMPEG_PID.exists():
        pid = read_pid(FFMPEG_PID)
        if pid:
            kill_pid(pid, tree=True, names=("ffmpeg.exe",))
        clear_pid(FFMPEG_PID)


def run_engine(local_out: str | None = None) -> int:
    ensure_dirs()
    write_pid(ENGINE_PID, os.getpid())
    cfg = load_config()
    try:
        if stop_requested():
            return 0
        if not find_ffmpeg():
            raise RuntimeError("FFmpeg is missing. Reinstall 24/7 Live Creator.")
        playlist = str(cfg.get("playlist") or "").strip()
        if not playlist:
            raise RuntimeError("No playlist saved. Open the software and paste a playlist.")
        if not local_out and not extract_stream_key(str(cfg.get("stream_key") or "")):
            raise RuntimeError("No YouTube stream key saved.")
        library = ensure_video_library(cfg)
        write_status(state="preparing", message="Reading playlist...", error="", started_at=utc_now())
        log_line(f"Engine starting. Video folder: {library}")
        sources = resolve_playlist(playlist)
        log_line(f"Playlist resolved: {len(sources)} video(s).")
        preset = RESOLUTIONS.get(str(cfg.get("resolution") or "1080p"), RESOLUTIONS["1080p"])
        work_id = playlist_id(
            playlist + "|" + str(cfg.get("resolution") or "1080p") + "|" + str(preset["bitrate"])
        )
        prepared = prepare_ready_files(sources, cfg, work_id)
        concat_path = write_concat_file(prepared, work_id)
        stream_loop(prepared, concat_path, cfg, local_out=local_out)
        write_status(state="idle", message="Live stopped", now_playing="", live_since="")
        log_line("Engine stopped.")
        return 0
    except Exception as exc:
        message = str(exc) or exc.__class__.__name__
        if message == "Stopped" or stop_requested():
            write_status(state="idle", message="Live stopped", now_playing="", error="")
            log_line("Engine stopped.")
            return 0
        write_status(state="error", message=message, error=message)
        log_line(f"ERROR: {message}")
        return 2
    finally:
        clear_pid(ENGINE_PID)
        clear_pid(FFMPEG_PID)
        clear_pid(CHILD_PID)


def pythonw_exe() -> str:
    if frozen():
        return python_exe()
    exe = Path(python_exe())
    sibling = exe.with_name("pythonw.exe")
    return str(sibling if sibling.exists() else exe)


def watchdog_launcher() -> Path:
    bat = ROOT / "WATCHDOG.bat"
    if bat.exists():
        return bat
    return Path(pythonw_exe())


def install_startup_task() -> None:
    launcher = watchdog_launcher()
    task_cmd = f'"{launcher}"' if launcher.suffix.lower() == ".bat" else f'"{launcher}" --watchdog'
    result = subprocess.run(
        [
            "schtasks",
            "/Create",
            "/TN",
            WATCHDOG_TASK,
            "/SC",
            "ONLOGON",
            "/TR",
            task_cmd,
            "/F",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=CREATE_NO_WINDOW,
    )
    if result.returncode != 0:
        ps = (
            f"$action = New-ScheduledTaskAction -Execute '{launcher}'"
            + ("" if launcher.suffix.lower() == ".bat" else " -Argument '--watchdog'")
            + "; "
            "$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
            "$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited; "
            f"Register-ScheduledTask -TaskName '{WATCHDOG_TASK}' -Action $action -Trigger $trigger -Principal $principal -Force | Out-Null"
        )
        fallback = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            creationflags=CREATE_NO_WINDOW,
        )
        if fallback.returncode != 0:
            detail = (fallback.stderr or result.stderr or result.stdout or "unknown error").strip().splitlines()
            log_line("Scheduled watchdog task was not created: " + (detail[-1] if detail else "unknown error"))
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    if startup.exists():
        try:
            start_line = f'start "" "{launcher}" --watchdog' if launcher.suffix.lower() != ".bat" else f'start "" "{launcher}"'
            (startup / "LiveCreatorWatchdog.bat").write_text(
                "@echo off\r\n"
                f"{start_line}\r\n",
                encoding="utf-8",
            )
        except OSError as exc:
            log_line(f"Startup folder watchdog was not created: {exc}")


def start_watchdog() -> None:
    ensure_dirs()
    if process_alive(read_pid(WATCHDOG_PID), helper_names()):
        return
    log_handle = (LOGS / "watchdog.log").open("a", encoding="utf-8")
    try:
        subprocess.Popen(
            launch_command("watchdog"),
            cwd=str(ROOT),
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            close_fds=False,
        )
    finally:
        log_handle.close()


def start_lock_fresh() -> bool:
    try:
        return (time.time() - START_LOCK.stat().st_mtime) < 20
    except OSError:
        return False


def acquire_start_lock() -> bool:
    try:
        fd = os.open(str(START_LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        return True
    except FileExistsError:
        return False


def start_supervisor(user_start: bool = True) -> None:
    ensure_dirs()
    if is_live_running():
        if user_start:
            raise RuntimeError("Live is already running.")
        return
    if not user_start and (stop_requested() or not live_wanted()):
        return
    if not acquire_start_lock():
        if is_live_running():
            if user_start:
                raise RuntimeError("Live is already running.")
            return
        if start_lock_fresh():
            for _ in range(25):
                if is_live_running():
                    return
                if not user_start and (stop_requested() or not live_wanted()):
                    return
                time.sleep(0.2)
            if is_live_running() or start_lock_fresh():
                if user_start and not is_live_running():
                    raise RuntimeError("Live is already starting.")
                return
        try:
            START_LOCK.unlink()
        except OSError:
            pass
        if not acquire_start_lock():
            if user_start:
                raise RuntimeError("Live is already starting.")
            return
    try:
        if user_start:
            set_wanted(True)
            clear_stop_flag()
            install_startup_task()
        elif stop_requested() or not live_wanted():
            return
        start_watchdog()
        log_handle = (LOGS / "supervisor.log").open("a", encoding="utf-8")
        try:
            subprocess.Popen(
                launch_command("supervisor"),
                cwd=str(ROOT),
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                close_fds=False,
            )
        finally:
            log_handle.close()
        for _ in range(25):
            if is_live_running():
                return
            if not user_start and (stop_requested() or not live_wanted()):
                return
            time.sleep(0.2)
    finally:
        try:
            START_LOCK.unlink()
        except OSError:
            pass


def main(argv: list[str]) -> int:
    ensure_dirs()
    if "--stop" in argv:
        request_stop()
        return 0
    if "--status" in argv:
        print(json.dumps(read_status(), indent=2))
        return 0
    local_out = None
    if "--local-out" in argv:
        idx = argv.index("--local-out")
        if idx + 1 < len(argv):
            local_out = argv[idx + 1]
    return run_engine(local_out=local_out)


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGINT, lambda *_: request_stop())
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
