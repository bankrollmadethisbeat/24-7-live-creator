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
PREPARE_FLAG = DATA / "prepare.flag"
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
NORMALIZE_WORKERS = 3
PLAYLIST_IDS_FILE = "playlist-ids.json"
AUDIO_CACHE_FILE = "audio-ok.json"
GOP_CACHE_FILE = "gop-ok.json"
MAX_LIVE_IDR_GAP = 2.5
VIDEO_ID_RE = re.compile(r"(?:^|\s-\s)([A-Za-z0-9_-]{11})(?:\s-\s|$)")
CHILD_LOCK = threading.Lock()
STATUS_LOCK = threading.Lock()
ACTIVE_CHILDREN: set[int] = set()
ENCODER_CACHE: str | None = None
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


def redact_text(text: str, key: str = "") -> str:
    clean = str(text or "")
    secret = extract_stream_key(key)
    if not secret:
        try:
            if CONFIG_PATH.exists():
                loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    secret = extract_stream_key(str(loaded.get("stream_key") or ""))
        except Exception:
            secret = ""
    if secret:
        clean = clean.replace(secret, "****")
    return re.sub(r"((?:rtmps?)://[^\s\"']+/live2/)[^\s\"']+", r"\1****", clean, flags=re.I)


def redact_log_files() -> None:
    ensure_dirs()
    if not LOGS.exists():
        return
    for path in LOGS.iterdir():
        if not path.is_file():
            continue
        try:
            original = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        redacted = redact_text(original)
        if redacted != original:
            try:
                path.write_text(redacted, encoding="utf-8")
            except OSError:
                pass


def python_exe() -> str:
    if frozen():
        return str(Path(sys.executable).resolve())
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        sibling = exe.with_name("python.exe")
        if sibling.exists():
            return str(sibling)
    return str(exe)


def launch_command(mode: str, extra: list[str] | None = None) -> list[str]:
    extra = extra or []
    if frozen():
        return [python_exe(), f"--{mode}", *extra]
    script = {
        "engine": "engine.py",
        "supervisor": "supervisor.py",
        "watchdog": "watchdog.py",
    }[mode]
    runner = pythonw_exe() if mode in {"supervisor", "watchdog"} else python_exe()
    return [runner, str(Path(__file__).resolve().parent / script), *extra]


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
    with STATUS_LOCK:
        current = read_status()
        current.update(fields)
        current["updated_at"] = utc_now()
        tmp = STATUS_PATH.with_name(f"status.{threading.get_ident()}.tmp")
        payload = json.dumps(current, indent=2)
        last_error: OSError | None = None
        for _ in range(8):
            try:
                tmp.write_text(payload, encoding="utf-8")
                tmp.replace(STATUS_PATH)
                return
            except OSError as exc:
                last_error = exc
                time.sleep(0.05)
        if last_error:
            raise last_error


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
    line = f"[{stamp}] {redact_text(message)}"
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


def prepare_requested() -> bool:
    return PREPARE_FLAG.exists()


def set_prepare(enabled: bool) -> None:
    ensure_dirs()
    if enabled:
        PREPARE_FLAG.write_text("prepare", encoding="utf-8")
        return
    try:
        PREPARE_FLAG.unlink()
    except OSError:
        pass


def request_stop() -> None:
    ensure_dirs()
    set_wanted(False)
    set_prepare(False)
    STOP_FLAG.write_text("stop", encoding="utf-8")
    write_status(state="stopping", message="Stopping...")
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
    if ".temp." in name or name.endswith(".temp.mp4"):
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


def max_idr_gap(path: Path) -> float | None:
    probe = find_ffprobe()
    if not probe:
        return None
    try:
        result = subprocess.run(
            [
                str(probe),
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-skip_frame",
                "nokey",
                "-show_entries",
                "frame=key_frame,pts_time",
                "-of",
                "csv=p=0",
                str(path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=180,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    times: list[float] = []
    for line in (result.stdout or "").splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 2:
            continue
        if parts[0] not in {"1", "1.0"}:
            continue
        try:
            times.append(float(parts[1]))
        except ValueError:
            continue
    if len(times) < 2:
        return None
    return max(later - earlier for earlier, later in zip(times, times[1:]))


def file_has_live_gop(path: Path) -> bool:
    gap = max_idr_gap(path)
    return gap is not None and gap <= MAX_LIVE_IDR_GAP


def gop_cache_path(ready_dir: Path) -> Path:
    return ready_dir / GOP_CACHE_FILE


def remember_live_gop(path: Path) -> None:
    cache_path = gop_cache_path(path.parent)
    cache: dict = {}
    if cache_path.exists():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cache = loaded
        except (OSError, json.JSONDecodeError):
            cache = {}
    try:
        stat = path.stat()
    except OSError:
        return
    cache[path.name] = {"size": stat.st_size, "mtime": int(stat.st_mtime)}
    try:
        cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    except OSError:
        pass


def cached_live_gop(path: Path) -> bool:
    cache_path = gop_cache_path(path.parent)
    if not cache_path.exists():
        return False
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
        stat = path.stat()
    except (OSError, json.JSONDecodeError):
        return False
    item = cache.get(path.name) if isinstance(cache, dict) else None
    if not isinstance(item, dict):
        return False
    return int(item.get("size") or 0) == stat.st_size and int(item.get("mtime") or 0) == int(stat.st_mtime)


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


def audio_cache_path(folder: Path) -> Path:
    return folder / AUDIO_CACHE_FILE


def audio_stamp(path: Path) -> str:
    stat = path.stat()
    return f"{stat.st_size}:{int(stat.st_mtime)}"


def load_audio_cache(folder: Path) -> dict[str, str]:
    path = audio_cache_path(folder)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_audio_cache(folder: Path, cache: dict[str, str]) -> None:
    try:
        audio_cache_path(folder).write_text(json.dumps(cache, indent=2), encoding="utf-8")
    except OSError:
        pass


def cached_real_audio(path: Path) -> bool | None:
    try:
        stamp = audio_stamp(path)
    except OSError:
        return None
    cached = load_audio_cache(path.parent).get(path.name)
    if cached == stamp:
        return True
    return None


def remember_real_audio(path: Path) -> None:
    try:
        stamp = audio_stamp(path)
    except OSError:
        return
    cache = load_audio_cache(path.parent)
    cache[path.name] = stamp
    save_audio_cache(path.parent, cache)


def file_has_real_audio(path: Path) -> bool:
    cached = cached_real_audio(path)
    if cached is True:
        return True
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
        remember_real_audio(path)
        return True
    has_audio = max(peaks) > -70.0
    if has_audio:
        remember_real_audio(path)
    return has_audio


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
                timeout=300,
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


def playlist_ids_path(dest_dir: Path) -> Path:
    return dest_dir / PLAYLIST_IDS_FILE


def load_saved_playlist_ids(dest_dir: Path) -> list[str]:
    path = playlist_ids_path(dest_dir)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    ids = []
    seen = set()
    for item in data:
        video_id = str(item or "").strip()
        if video_id and video_id not in seen:
            ids.append(video_id)
            seen.add(video_id)
    return ids


def save_playlist_ids(dest_dir: Path, video_ids: list[str]) -> None:
    if not video_ids:
        return
    try:
        playlist_ids_path(dest_dir).write_text(json.dumps(video_ids, indent=2), encoding="utf-8")
    except OSError:
        pass


def ids_from_download_names(dest_dir: Path) -> list[str]:
    ids = []
    seen = set()
    for path in collect_local_videos(dest_dir):
        match = VIDEO_ID_RE.search(path.stem)
        if not match:
            continue
        video_id = match.group(1)
        if video_id not in seen:
            ids.append(video_id)
            seen.add(video_id)
    return ids


def local_playlist_files(dest_dir: Path) -> list[Path]:
    files = videos_with_audio(collect_local_videos(dest_dir))
    files.sort(key=lambda path: path.name.lower())
    return files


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


def video_id_from_name(path: Path) -> str:
    match = VIDEO_ID_RE.search(path.stem)
    return match.group(1) if match else ""


def video_files_for_id(dest_dir: Path, video_id: str) -> list[Path]:
    matches = []
    marker = f" - {video_id} - "
    for path in collect_local_videos(dest_dir):
        if video_id_from_name(path) == video_id or marker in f" {path.name} ":
            if file_has_real_audio(path):
                matches.append(path)
            else:
                log_line(f"Skipping video with no audio: {path.name}")
    return matches


def id_download_files(dest_dir: Path, video_id: str) -> list[Path]:
    marker = f" - {video_id} - "
    files = []
    if not dest_dir.exists():
        return files
    for path in dest_dir.rglob("*"):
        if not path.is_file():
            continue
        if video_id_from_name(path) == video_id or marker in f" {path.name} " or video_id in path.name:
            files.append(path)
    return files


def clear_incomplete_downloads_for_id(dest_dir: Path, video_id: str) -> None:
    for path in id_download_files(dest_dir, video_id):
        complete = is_complete_video_file(path) and file_has_real_audio(path)
        if complete:
            continue
        log_line(f"Removing incomplete download for {video_id}: {path.name}")
        try:
            path.unlink()
        except OSError:
            pass


def existing_audio_file(video_id: str, dest_dir: Path) -> Path | None:
    search_dirs = [dest_dir]
    library = download_root()
    if library != dest_dir:
        search_dirs.append(library)
    for folder in search_dirs:
        matches = video_files_for_id(folder, video_id)
        if matches:
            matches.sort(key=lambda path: (0 if path.parent == dest_dir else 1, path.name.lower()))
            return matches[0]
    return None


def ordered_playlist_files(dest_dir: Path, video_ids: list[str]) -> list[Path]:
    files = []
    for video_id in video_ids:
        match = existing_audio_file(video_id, dest_dir)
        if match:
            files.append(match)
    return files


def missing_playlist_ids(dest_dir: Path, video_ids: list[str]) -> list[str]:
    return [video_id for video_id in video_ids if existing_audio_file(video_id, dest_dir) is None]


def download_one_id(video_id: str, dest_dir: Path, index: int) -> None:
    if existing_audio_file(video_id, dest_dir):
        log_line(f"Skipping already downloaded video with audio: {video_id}")
        return
    clear_incomplete_downloads_for_id(dest_dir, video_id)
    outtmpl = str(dest_dir / f"{index:03d} - {video_id} - %(title).70B.%(ext)s")
    for attempt in range(3):
        for client in YOUTUBE_CLIENTS:
            if stop_requested():
                raise RuntimeError("Stopped")
            run_yt_dlp(f"https://www.youtube.com/watch?v={video_id}", dest_dir, client, outtmpl)
            if existing_audio_file(video_id, dest_dir):
                return
            clear_incomplete_downloads_for_id(dest_dir, video_id)
        log_line(f"Retrying video {video_id} with audio ({attempt + 1}/3).")
    raise RuntimeError(f"Could not download video {video_id} with audio.")


def download_ids_parallel(video_ids: list[str], dest_dir: Path) -> None:
    pending = []
    skipped = 0
    for index, video_id in enumerate(video_ids, start=1):
        if existing_audio_file(video_id, dest_dir):
            skipped += 1
            log_line(f"Skipping already downloaded video with audio: {video_id}")
            continue
        pending.append((index, video_id))
    if skipped:
        write_status(
            state="downloading",
            message=f"Skipped {skipped} video(s) already downloaded with audio.",
            index=skipped,
            total=len(video_ids),
        )
    if not pending:
        return
    workers = min(DOWNLOAD_WORKERS, len(pending))
    log_line(f"Downloading {len(pending)} video(s) with {workers} at a time.")
    write_status(
        state="downloading",
        message=f"Downloading {len(pending)} videos, {workers} at a time...",
        index=skipped,
        total=len(video_ids),
    )
    done = skipped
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


def download_missing_ids(video_ids: list[str], dest_dir: Path, playlist_ids: list[str] | None = None) -> None:
    order = playlist_ids or video_ids
    for video_id in video_ids:
        if stop_requested():
            raise RuntimeError("Stopped")
        if existing_audio_file(video_id, dest_dir):
            log_line(f"Skipping already downloaded video with audio: {video_id}")
            continue
        log_line(f"Downloading video with audio: {video_id}")
        write_status(state="downloading", message=f"Downloading audio for {video_id}...")
        try:
            index = order.index(video_id) + 1 if video_id in order else 1
            download_one_id(video_id, dest_dir, index)
        except RuntimeError as exc:
            if str(exc) == "Stopped" or stop_requested():
                raise
            log_line(str(exc))


def download_url(url: str, dest_dir: Path) -> list[Path]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    video_ids: list[str] = []
    if is_youtube_url(url):
        write_status(state="preparing", message="Checking playlist for videos...")
        video_ids = list_youtube_ids(url)
        if video_ids:
            save_playlist_ids(dest_dir, video_ids)
    if not video_ids:
        video_ids = load_saved_playlist_ids(dest_dir)
    expected = len(video_ids) if video_ids else 1
    purge_silent_videos(dest_dir)
    if video_ids:
        for video_id in video_ids:
            if not existing_audio_file(video_id, dest_dir):
                clear_incomplete_downloads_for_id(dest_dir, video_id)
        skipped = len(video_ids) - len(missing_playlist_ids(dest_dir, video_ids))
        missing_count = expected - skipped
        if skipped:
            log_line(f"Skipping {skipped} playlist video(s) already downloaded with audio.")
            write_status(
                state="preparing",
                message=f"Skipping {skipped} video(s) already downloaded with audio...",
                index=skipped,
                total=expected,
            )
        if not missing_playlist_ids(dest_dir, video_ids):
            files = ordered_playlist_files(dest_dir, video_ids)
            log_line(f"Using {len(files)} downloaded video(s) with audio from {dest_dir}.")
            write_status(state="preparing", message=f"Using {len(files)} downloaded videos...")
            return require_audio(files)
        if skipped:
            log_line(f"Downloading {missing_count} missing playlist video(s) with audio.")
            write_status(
                state="downloading",
                message=f"Downloading {missing_count} missing video(s) with audio...",
                index=skipped,
                total=expected,
            )
        else:
            log_line(f"Downloading all {expected} playlist videos with audio: {url}")
            write_status(
                state="downloading",
                message=f"Downloading all {expected} playlist videos with audio...",
                index=0,
                total=expected,
            )
        attempt = 1
        stalled = 0
        while not stop_requested():
            missing = missing_playlist_ids(dest_dir, video_ids)
            if not missing:
                break
            have = expected - len(missing)
            if attempt == 1 and have == 0:
                log_line(f"Try {attempt}: downloading all {expected} playlist videos with audio.")
                write_status(
                    state="downloading",
                    message=f"Try {attempt}: downloading all {expected} playlist videos with audio...",
                    index=0,
                    total=expected,
                )
            else:
                log_line(f"Try {attempt}: downloading {len(missing)} missed playlist video(s) with audio.")
                write_status(
                    state="downloading",
                    message=f"Try {attempt}: downloading {len(missing)} missed video(s) with audio...",
                    index=have,
                    total=expected,
                )
            try:
                if attempt == 1:
                    download_ids_parallel(video_ids, dest_dir)
                else:
                    download_missing_ids(missing, dest_dir, video_ids)
            except RuntimeError:
                if stop_requested():
                    raise
                log_line(f"Try {attempt} missed some videos. Trying the missed videos again.")
            purge_silent_videos(dest_dir)
            for video_id in missing_playlist_ids(dest_dir, video_ids):
                clear_incomplete_downloads_for_id(dest_dir, video_id)
            still_missing = missing_playlist_ids(dest_dir, video_ids)
            if not still_missing:
                break
            if len(still_missing) >= len(missing):
                stalled += 1
            else:
                stalled = 0
            if stalled >= 3:
                break
            attempt += 1
        if stop_requested():
            raise RuntimeError("Stopped")
        files = ordered_playlist_files(dest_dir, video_ids)
        missing = missing_playlist_ids(dest_dir, video_ids)
        if missing or len(files) != expected:
            raise RuntimeError(
                f"Only {len(files)} of {expected} playlist videos downloaded with audio. Press PREPARE VIDEOS again."
            )
        save_playlist_ids(dest_dir, video_ids)
        return require_audio(files)

    existing = local_playlist_files(dest_dir)
    if existing:
        log_line(f"Using {len(existing)} downloaded video(s) with audio from {dest_dir}.")
        write_status(state="preparing", message=f"Using {len(existing)} downloaded videos...")
        return require_audio(existing)
    log_line(f"Downloading playlist: {url}")
    write_status(state="downloading", message=f"Downloading playlist videos with audio to {video_library()}...")
    last_code = 1
    for client in YOUTUBE_CLIENTS:
        if stop_requested():
            raise RuntimeError("Stopped")
        log_line(f"Trying YouTube client: {client}")
        last_code = run_yt_dlp(url, dest_dir, client)
        purge_silent_videos(dest_dir)
        files = videos_with_audio(collect_local_videos(dest_dir))
        if files:
            if last_code != 0:
                log_line(f"yt-dlp finished with code {last_code}; using {len(files)} video(s) with audio.")
            return require_audio(files)
        log_line(f"Client {client} produced 0 video(s) with audio.")
    raise RuntimeError("No playlist videos downloaded with audio. Press PREPARE VIDEOS again.")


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


def stream_fps(value: str | None) -> float:
    text = str(value or "0/1")
    if "/" in text:
        left, _, right = text.partition("/")
        try:
            denom = float(right or 1)
            return float(left or 0) / denom if denom else 0.0
        except ValueError:
            return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def preferred_encoder() -> str:
    global ENCODER_CACHE
    if ENCODER_CACHE:
        return ENCODER_CACHE
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        ENCODER_CACHE = "libx264"
        return ENCODER_CACHE
    for name in ("h264_nvenc", "h264_qsv", "h264_amf"):
        result = subprocess.run(
            [
                str(ffmpeg),
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=128x128:d=0.2",
                "-c:v",
                name,
                "-f",
                "null",
                "NUL",
            ],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
        )
        if result.returncode == 0:
            ENCODER_CACHE = name
            log_line(f"Using {name} to prepare videos.")
            return name
    ENCODER_CACHE = "libx264"
    return ENCODER_CACHE


def source_matches_live(source: Path, cfg: dict) -> bool:
    preset = RESOLUTIONS.get(str(cfg.get("resolution") or "1080p"), RESOLUTIONS["1080p"])
    fps = int(cfg.get("fps") or 30)
    info = media_info(source)
    video = info.get("video") or {}
    audio = info.get("audio") or {}
    if video.get("codec_name") != "h264" or audio.get("codec_name") != "aac":
        return False
    if int(video.get("width") or 0) != int(preset["w"]) or int(video.get("height") or 0) != int(preset["h"]):
        return False
    if str(video.get("pix_fmt") or "") not in {"yuv420p", "yuvj420p"}:
        return False
    if abs(stream_fps(video.get("avg_frame_rate") or video.get("r_frame_rate")) - fps) > 0.2:
        return False
    if int(audio.get("sample_rate") or 0) != 44100 or int(audio.get("channels") or 0) != 2:
        return False
    return file_has_live_gop(source)


def run_ffmpeg(cmd: list[str], source_name: str) -> None:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
    track_child(proc.pid)
    try:
        while proc.poll() is None:
            if stop_requested():
                kill_pid(proc.pid, tree=True, names=("ffmpeg.exe",))
                raise RuntimeError("Stopped")
            time.sleep(0.3)
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to prepare video: {source_name}")
    finally:
        untrack_child(proc.pid)


def normalize_video(source: Path, dest: Path, cfg: dict) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg was not found. Reinstall 24/7 Live Creator.")
    preset = RESOLUTIONS.get(str(cfg.get("resolution") or "1080p"), RESOLUTIONS["1080p"])
    fps = int(cfg.get("fps") or 30)
    info = media_info(source)
    if info["audio"] is None:
        raise RuntimeError(f"Cannot prepare a silent video: {source.name}")
    if source_matches_live(source, cfg):
        run_ffmpeg(
            [
                str(ffmpeg),
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-c",
                "copy",
                str(dest),
            ],
            source.name,
        )
        if not file_has_live_gop(dest):
            raise RuntimeError(f"Prepared video keyframes are too far apart for YouTube live: {dest.name}")
        remember_live_gop(dest)
        return
    encoder = preferred_encoder()
    vf = (
        f"scale={preset['w']}:{preset['h']}:force_original_aspect_ratio=decrease,"
        f"pad={preset['w']}:{preset['h']}:(ow-iw)/2:(oh-ih)/2,"
        f"fps={fps},format=yuv420p"
    )
    cmd = [
        str(ffmpeg),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-vf",
        vf,
        "-c:v",
        encoder,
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
        "-force_key_frames",
        "expr:gte(t,n_forced*2)",
        "-bf",
        "0",
        "-pix_fmt",
        "yuv420p",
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
        str(dest),
    ]
    if encoder == "libx264":
        cmd[-1:-1] = [
            "-preset",
            "ultrafast",
            "-profile:v",
            "high",
            "-sc_threshold",
            "0",
            "-x264-params",
            f"keyint={fps * 2}:min-keyint={fps * 2}:scenecut=0",
        ]
    elif encoder == "h264_nvenc":
        cmd[-1:-1] = ["-preset", "p1", "-tune", "ll", "-profile:v", "high", "-forced-idr", "1", "-strict_gop", "1"]
    else:
        cmd[-1:-1] = ["-profile:v", "high"]
    run_ffmpeg(cmd, source.name)
    if not file_has_live_gop(dest):
        raise RuntimeError(f"Prepared video keyframes are too far apart for YouTube live: {dest.name}")
    remember_live_gop(dest)


def prepare_one_ready(index: int, source: Path, dest: Path, cfg: dict, total: int) -> dict:
    if stop_requested():
        raise RuntimeError("Stopped")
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
        if not file_has_audio(dest):
            needs_build = True
    if dest.exists() and not cached_live_gop(dest) and not file_has_live_gop(dest):
        needs_build = True
    if needs_build:
        normalize_video(source, dest, cfg)
    info = media_info(dest)
    if info["audio"] is None:
        raise RuntimeError(f"Prepared video has no audio: {dest.name}")
    if not cached_live_gop(dest):
        if not file_has_live_gop(dest):
            raise RuntimeError(f"Prepared video keyframes are too far apart for YouTube live: {dest.name}")
        remember_live_gop(dest)
    remember_real_audio(dest)
    return {
        "path": dest,
        "title": source.stem,
        "duration": max(info["duration"], 0.1),
    }


def prepare_ready_files(sources: list[Path], cfg: dict, work_id: str) -> list[dict]:
    ready_dir = ready_root(cfg) / work_id
    ready_dir.mkdir(parents=True, exist_ok=True)
    total = len(sources)
    jobs = []
    for index, source in enumerate(sources, start=1):
        jobs.append((index, source, ready_dir / ready_name(index, source)))
    prepared: list[dict | None] = [None] * total
    workers = min(NORMALIZE_WORKERS, total) or 1
    log_line(f"Preparing {total} video(s) with {workers} at a time.")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(prepare_one_ready, index, source, dest, cfg, total): index
            for index, source, dest in jobs
        }
        for future in as_completed(futures):
            if stop_requested():
                raise RuntimeError("Stopped")
            index = futures[future]
            prepared[index - 1] = future.result()
    return [item for item in prepared if item is not None]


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
    live_message = (
        "Sending to YouTube — looping until you press STOP. "
        "YouTube can still end the live for copyright. Check YouTube Studio."
    )
    write_status(
        state="live",
        message=live_message,
        live_since=utc_now(),
        total=len(prepared),
        error="",
    )
    log_line("Stream started. Looping until STOP.")
    backoff = 3
    stream_key = extract_stream_key(str(cfg.get("stream_key") or ""))
    while not stop_requested():
        log_path = LOGS / "ffmpeg-live.log"
        with log_path.open("a", encoding="utf-8", errors="ignore") as log:
            log.write("\n$ ffmpeg loop start\n")
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
        last_frame = {"at": time.time()}

        def pump_log() -> None:
            if proc.stdout is None:
                return
            buf = b""
            with log_path.open("a", encoding="utf-8", errors="ignore") as log:
                while True:
                    chunk = proc.stdout.read(256)
                    if not chunk:
                        break
                    buf += chunk
                    while True:
                        newline = buf.find(b"\n")
                        carriage = buf.find(b"\r")
                        cuts = [index for index in (newline, carriage) if index >= 0]
                        if not cuts:
                            break
                        index = min(cuts)
                        raw, buf = buf[:index], buf[index + 1 :]
                        line = redact_text(raw.decode("utf-8", "ignore"), stream_key)
                        if "frame=" in line or "bitrate=" in line:
                            last_frame["at"] = time.time()
                        log.write(line + "\n")
                        log.flush()
                if buf:
                    line = redact_text(buf.decode("utf-8", "ignore"), stream_key)
                    if "frame=" in line or "bitrate=" in line:
                        last_frame["at"] = time.time()
                    log.write(line + "\n")

        threading.Thread(target=pump_log, daemon=True).start()
        write_pid(FFMPEG_PID, proc.pid)
        started = time.time()
        while proc.poll() is None:
            if stop_requested():
                kill_pid(proc.pid, tree=True, names=("ffmpeg.exe",))
                break
            if time.time() - last_frame["at"] > 25:
                log_line("YouTube stopped receiving video. Reconnecting...")
                kill_pid(proc.pid, tree=True, names=("ffmpeg.exe",))
                break
            elapsed = time.time() - started
            index, title = now_playing_at(prepared, elapsed)
            write_status(
                state="live",
                message=live_message,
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


def current_work_id(cfg: dict) -> str:
    playlist = str(cfg.get("playlist") or "").strip()
    preset = RESOLUTIONS.get(str(cfg.get("resolution") or "1080p"), RESOLUTIONS["1080p"])
    return playlist_id(
        playlist + "|" + str(cfg.get("resolution") or "1080p") + "|" + str(preset["bitrate"]) + "|gop2-idr"
    )


def load_prepared_files(cfg: dict) -> list[dict]:
    work_id = current_work_id(cfg)
    ready_dir = ready_root(cfg) / work_id
    concat_path = ready_dir / "playlist.ffconcat"
    if not concat_path.exists():
        return []
    files = sorted(
        [path for path in ready_dir.glob("*.mp4") if path.is_file() and path.stat().st_size > 0],
        key=lambda path: path.name.lower(),
    )
    prepared = []
    for path in files:
        info = media_info(path)
        if info["audio"] is None:
            return []
        if not cached_live_gop(path):
            return []
        prepared.append(
            {
                "path": path,
                "title": path.stem,
                "duration": max(info["duration"], 0.1),
            }
        )
    return prepared


def videos_are_ready(cfg: dict | None = None) -> bool:
    cfg = cfg or load_config()
    if not str(cfg.get("playlist") or "").strip():
        return False
    ready_dir = ready_root(cfg) / current_work_id(cfg)
    concat_path = ready_dir / "playlist.ffconcat"
    if not concat_path.exists():
        return False
    files = [path for path in ready_dir.glob("*.mp4") if path.is_file() and path.stat().st_size > 0]
    return bool(files) and all(cached_live_gop(path) for path in files)


def run_engine(local_out: str | None = None, prepare_only: bool = False) -> int:
    ensure_dirs()
    redact_log_files()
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
        if not prepare_only and not local_out and not extract_stream_key(str(cfg.get("stream_key") or "")):
            raise RuntimeError("No YouTube stream key saved.")
        library = ensure_video_library(cfg)
        work_id = current_work_id(cfg)
        if prepare_only:
            write_status(state="preparing", message="Reading downloaded videos...", error="", started_at=utc_now())
            log_line(f"Preparing videos. Video folder: {library}")
            sources = resolve_playlist(playlist)
            log_line(f"Using {len(sources)} downloaded video(s).")
            prepared = prepare_ready_files(sources, cfg, work_id)
            write_concat_file(prepared, work_id)
            write_status(
                state="ready",
                message="Videos ready. Press GO LIVE 24/7.",
                now_playing="",
                index=len(prepared),
                total=len(prepared),
                error="",
                live_since="",
            )
            log_line(f"Videos ready: {len(prepared)}.")
            return 0
        prepared = load_prepared_files(cfg)
        if not prepared:
            raise RuntimeError("Prepare videos first. Press PREPARE VIDEOS.")
        concat_path = ready_root(cfg) / work_id / "playlist.ffconcat"
        log_line(f"Going live with {len(prepared)} prepared video(s).")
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
    cleanup_legacy_watchdogs()


def cleanup_legacy_watchdogs() -> None:
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    if startup.exists():
        for name in ("DreCashLiveWatchdog.bat", "LiveCreatorWatchdog.bat"):
            path = startup / name
            if path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass
    if not frozen():
        return
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | "
                "Where-Object { $_.CommandLine -like '*watchdog.py*' } | "
                "Select-Object -ExpandProperty ProcessId",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError:
        return
    for line in (result.stdout or "").splitlines():
        try:
            pid = int(line.strip())
        except ValueError:
            continue
        if pid > 0 and pid != os.getpid():
            kill_pid(pid, tree=True)


def start_watchdog() -> None:
    ensure_dirs()
    cleanup_legacy_watchdogs()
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


def start_supervisor(user_start: bool = True, prepare_only: bool = False) -> None:
    ensure_dirs()
    if is_live_running():
        if user_start:
            raise RuntimeError("Live is already running." if not prepare_only else "Videos are already being prepared.")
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
            clear_stop_flag()
            if prepare_only:
                set_prepare(True)
                set_wanted(False)
            else:
                set_prepare(False)
                set_wanted(True)
                install_startup_task()
        elif stop_requested() or not live_wanted():
            return
        if not prepare_only:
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
    return run_engine(local_out=local_out, prepare_only="--prepare" in argv)


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGINT, lambda *_: request_stop())
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
