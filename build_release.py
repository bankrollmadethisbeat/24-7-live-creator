"""Build the public 24/7 Live Creator installer."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist" / "LiveCreator"
RELEASE = ROOT / "release"
FFMPEG_SRC = ROOT / "tools" / "ffmpeg"
NODE_SRC = Path(r"C:\Program Files\nodejs\node.exe")
NODE_LICENSE_CANDIDATES = [
    Path(r"C:\Program Files\nodejs\LICENSE"),
    ROOT / "packaging" / "NODE_LICENSE.txt",
]
ISCC_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    Path.home() / "AppData" / "Local" / "Programs" / "Inno Setup 6" / "ISCC.exe",
]


def run(cmd: list[str]) -> None:
    print(">", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def copy_file(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def main() -> int:
    if not (ROOT / "web" / "dist" / "index.html").exists():
        raise SystemExit("Build the web UI first.")
    if not (FFMPEG_SRC / "bin" / "ffmpeg.exe").exists() or not (FFMPEG_SRC / "bin" / "ffprobe.exe").exists():
        raise SystemExit("FFmpeg is missing from tools\\ffmpeg\\bin.")
    if not NODE_SRC.exists():
        raise SystemExit("Node.js was not found. Install Node.js before building the public release.")

    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onedir",
            "--noconsole",
            "--name",
            "LiveCreator",
            "--icon",
            str(ROOT / "assets" / "app.ico"),
            "--version-file",
            str(ROOT / "packaging" / "file_version_info.txt"),
            "--add-data",
            f"{ROOT / 'web' / 'dist'};web/dist",
            "--add-data",
            f"{ROOT / 'config.example.json'};.",
            "--collect-all",
            "yt_dlp",
            "--collect-all",
            "webview",
            "--collect-all",
            "clr_loader",
            "--hidden-import",
            "yt_dlp",
            "--hidden-import",
            "webview",
            "--hidden-import",
            "clr",
            "--hidden-import",
            "version",
            "--hidden-import",
            "updates",
            str(ROOT / "launcher.py"),
        ]
    )

    ffmpeg_dest = DIST / "tools" / "ffmpeg"
    copy_file(FFMPEG_SRC / "bin" / "ffmpeg.exe", ffmpeg_dest / "bin" / "ffmpeg.exe")
    copy_file(FFMPEG_SRC / "bin" / "ffprobe.exe", ffmpeg_dest / "bin" / "ffprobe.exe")
    if (FFMPEG_SRC / "LICENSE").exists():
        copy_file(FFMPEG_SRC / "LICENSE", ffmpeg_dest / "LICENSE")
    copy_file(ROOT / "assets" / "app.ico", DIST / "app.ico")
    copy_file(NODE_SRC, DIST / "tools" / "node" / "node.exe")
    node_license = next((path for path in NODE_LICENSE_CANDIDATES if path.exists()), None)
    if not node_license:
        raise SystemExit("Node.js license file was not found.")
    copy_file(node_license, DIST / "tools" / "node" / "LICENSE")

    RELEASE.mkdir(exist_ok=True)
    iscc = next((path for path in ISCC_CANDIDATES if path.exists()), None)
    if not iscc:
        raise SystemExit("Inno Setup compiler was not found.")
    run([str(iscc), str(ROOT / "packaging" / "LiveCreator.iss")])
    setup = RELEASE / "24-7-Live-Creator-Setup-1.3.0.exe"
    if not setup.exists():
        raise SystemExit("Installer was not created.")
    print(f"Release ready: {setup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
