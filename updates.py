"""Check GitHub Releases for a newer 24/7 Live Creator installer."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import webbrowser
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


def open_update_download() -> dict:
    info = check_for_update()
    target = info.get("url") or info.get("page") or ""
    if not info.get("available") or not allowed_update_url(str(target)):
        raise RuntimeError("No update download is available.")
    webbrowser.open(str(target))
    return {"ok": True, "url": str(target), "latest": info.get("latest")}
