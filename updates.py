"""Check GitHub Releases for a newer 24/7 Live Creator installer."""

from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from version import APP_NAME, APP_VERSION, GITHUB_OWNER, GITHUB_REPO

GITHUB_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
ALLOWED_HOSTS = {
    "github.com",
    "www.github.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "release-assets.githubusercontent.com",
}


def version_tuple(value: str) -> tuple[int, ...]:
    text = (value or "").strip().lstrip("vV")
    parts: list[int] = []
    for piece in text.split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts or (0,))


def is_newer(latest: str, current: str) -> bool:
    left = version_tuple(latest)
    right = version_tuple(current)
    length = max(len(left), len(right))
    left += (0,) * (length - len(left))
    right += (0,) * (length - len(right))
    return left > right


def allowed_update_url(url: str) -> bool:
    parsed = urlparse(url or "")
    return parsed.scheme == "https" and parsed.netloc.lower() in ALLOWED_HOSTS


def _headers() -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{APP_NAME}/{APP_VERSION}",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _asset_url(release: dict) -> str:
    assets = release.get("assets") or []
    setup = []
    for asset in assets:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if name.lower().endswith(".exe") and "setup" in name.lower() and allowed_update_url(url):
            setup.append(url)
    if setup:
        return setup[0]
    page = str(release.get("html_url") or "")
    return page if allowed_update_url(page) else ""


def check_for_update() -> dict:
    payload = {
        "current": APP_VERSION,
        "latest": APP_VERSION,
        "available": False,
        "url": "",
        "page": f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest",
        "notes": "",
        "error": "",
    }
    request = urllib.request.Request(GITHUB_API, headers=_headers())
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            release = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return payload
        payload["error"] = "Could not check GitHub for updates."
        return payload
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, UnicodeDecodeError):
        payload["error"] = "Could not check GitHub for updates."
        return payload

    if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
        return payload

    latest = str(release.get("tag_name") or release.get("name") or "").strip().lstrip("vV")
    if not latest:
        return payload
    payload["latest"] = latest
    payload["notes"] = str(release.get("body") or "").strip()[:500]
    payload["url"] = _asset_url(release)
    payload["page"] = str(release.get("html_url") or payload["page"])
    payload["available"] = is_newer(latest, APP_VERSION)
    return payload


def _installer_name(url: str, latest: str) -> str:
    name = Path(urlparse(url).path).name
    if name.lower().endswith(".exe") and "setup" in name.lower():
        return name
    return f"24-7-Live-Creator-Setup-{latest}.exe"


def download_update_installer() -> dict:
    from engine import ensure_video_library

    info = check_for_update()
    target = str(info.get("url") or "")
    asset_path = urlparse(target).path.lower()
    if not info.get("available") or not allowed_update_url(target) or not asset_path.endswith(".exe"):
        raise RuntimeError("No update download is available.")
    library = ensure_video_library()
    updates_dir = library / "updates"
    updates_dir.mkdir(parents=True, exist_ok=True)
    dest = updates_dir / _installer_name(target, str(info.get("latest") or "update"))
    if dest.exists() and dest.stat().st_size > 1_000_000:
        return {"ok": True, "path": str(dest), "latest": info.get("latest"), "cached": True}

    part = dest.with_suffix(dest.suffix + ".part")
    request = urllib.request.Request(
        target,
        headers={
            "Accept": "*/*",
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            final_url = response.geturl()
            if not allowed_update_url(final_url):
                raise RuntimeError("The update download came from an unexpected address.")
            with part.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    handle.write(chunk)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        if part.exists():
            part.unlink()
        raise RuntimeError("Could not download the update installer.") from exc
    if not part.exists() or part.stat().st_size < 1_000_000:
        if part.exists():
            part.unlink()
        raise RuntimeError("The update installer download was incomplete.")
    part.replace(dest)
    return {"ok": True, "path": str(dest), "latest": info.get("latest"), "cached": False}


def validated_installer(path: str) -> Path:
    from engine import video_library

    installer = Path(path)
    updates_dir = (video_library() / "updates").resolve()
    try:
        resolved = installer.resolve()
    except OSError as exc:
        raise RuntimeError("The downloaded installer could not be opened.") from exc
    if updates_dir not in resolved.parents or resolved.suffix.lower() != ".exe" or not resolved.is_file():
        raise RuntimeError("The downloaded installer could not be opened.")
    if resolved.stat().st_size < 1_000_000:
        raise RuntimeError("The downloaded installer is incomplete.")
    return resolved


def install_downloaded_update(path: str = "") -> dict:
    from engine import is_live_running, request_stop, wait_until_stopped

    if path:
        resolved = validated_installer(path)
        latest = ""
    else:
        saved = download_update_installer()
        resolved = validated_installer(str(saved.get("path") or ""))
        latest = str(saved.get("latest") or "")
    if is_live_running():
        request_stop()
        if not wait_until_stopped():
            raise RuntimeError("Stop the live before installing the update.")
    subprocess.Popen(
        [
            str(resolved),
            "/SILENT",
            "/NORESTART",
            "/SUPPRESSMSGBOXES",
            "/CLOSEAPPLICATIONS",
            "/FORCECLOSEAPPLICATIONS",
        ],
        close_fds=True,
    )
    return {"ok": True, "path": str(resolved), "latest": latest, "installing": True}


def open_downloaded_update(path: str) -> dict:
    return install_downloaded_update(path)
