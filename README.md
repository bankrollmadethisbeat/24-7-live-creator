# 24/7 Live Creator

24/7 YouTube live creator. Paste a playlist, go live, and it keeps looping until you stop it.

## Public install

1. Run `release\24-7-Live-Creator-Setup-1.3.5.exe`.
2. Open **24-7 Live Creator** from the Desktop, Start menu, or Windows search.
3. Edit the live title and description.
4. Paste a YouTube playlist URL, or choose a folder of videos.
5. Choose the video folder. Playlist videos download there, and the live plays from that folder.
6. Paste your YouTube stream key.
7. Press **PREPARE VIDEOS**, then **GO LIVE 24/7**.

The default video folder is `Videos\24-7 Live Creator`. Downloads are saved once, matching playback files are prepared in that same folder, and later starts reuse those files. Press **PREPARE VIDEOS** to download every playlist video with audio. The first try downloads the playlist. Later tries download only the videos that were missed. Videos already saved with audio are skipped. Playlist downloads run several videos at a time and only fetch up to the selected quality.

The live keeps running if you close the window. The installer does not need Python, FFmpeg, or Node.js on the PC.

When the app opens, it checks for a newer release. If one is available, press **UPDATE NOW** to download and install it from the app. After you paste a playlist or choose videos, the app shows the video names and count. Press **PREPARE VIDEOS** to download and prepare those files. Press **GO LIVE 24/7** after the videos are ready. Playlist downloads keep going until every video is saved with audio, including large playlists, then the folder loops.

GitHub: https://github.com/bankrollmadethisbeat/24-7-live-creator
Releases: https://github.com/bankrollmadethisbeat/24-7-live-creator/releases

## Stop

- Press **STOP** in the software, or
- Open Start menu **24/7 Live Creator > Stop Live**

## Reset

Press **RESET** to stop the live and delete downloaded and prepared video files in the video folder. The stream key and video folder stay saved. Videos in folders you picked yourself are left alone.

## YouTube Studio settings

These two settings keep a 24/7 stream from ending by itself:

- Auto-start: **ON**
- Auto-stop: **OFF**

Then copy the Stream key from **Go live → Stream**.

YouTube does not take the title or description from the stream key. Use **Copy title** and **Copy description**, then paste them into the YouTube Studio live page.

YouTube can end a live for copyright even while this app still shows LIVE. Only stream videos you own or have rights to use. If the public live disappears, check YouTube Studio.

## Keep it running

- Leave this PC powered on.
- The software blocks sleep while live.
- If the connection drops, it reconnects and keeps looping.
- If Windows restarts and you did not press STOP, the live starts again after you sign in.
- The stream key is stored in Local AppData, not in the install folder.

## What you can paste

- YouTube playlist URL
- YouTube video URL
- A folder of videos
- Video files, one path per line

If YouTube blocks downloads, export browser cookies to `%LOCALAPPDATA%\LiveCreator\cookies.txt` and try again.

Only stream videos you own or have rights to use.

## Build the installer

FFmpeg is not stored in the GitHub repo because the binaries are over GitHub's file size limit. `INSTALL.bat` downloads FFmpeg, or copy `ffmpeg.exe` and `ffprobe.exe` into `tools\ffmpeg\bin`.

```text
cd web
npm install
npm run build
cd ..
python build_release.py
```

The setup file is written to `release\24-7-Live-Creator-Setup-1.3.5.exe`.

Publish that installer as a GitHub Release asset named like `24-7-Live-Creator-Setup-1.3.5.exe` so installed copies can find the update.
