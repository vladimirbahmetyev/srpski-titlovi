<p align="center">
  <img src="installer/icon-1024.png" width="112" alt="Srpski titlovi">
</p>

<h1 align="center">Srpski titlovi</h1>

<p align="center">
  Automatic Serbian subtitles for any video in Chrome.<br>
  Pick a player on the page and subtitles appear on top of it.<br>
  Speech recognition runs <b>locally on your computer</b> (Whisper): no cloud, no subscription.
</p>

## Download

| | System | Installer | Version | Recognition |
|:-:|---|---|---|---|
| 🪟 | **Windows 10/11** (64-bit) | [**SrpskiTitlovi-Setup.exe**](https://github.com/vladimirbahmetyev/srpski-titlovi/raw/main/releases/SrpskiTitlovi-Setup.exe) | <!--win-->0.4.12 · 2026-12-18<!--/win--> | NVIDIA GPU: fast · without one: on the CPU, slower |
| 🍎 | **macOS 13+** (Apple Silicon M1–M4) | [**SrpskiTitlovi.dmg**](https://github.com/vladimirbahmetyev/srpski-titlovi/raw/main/releases/SrpskiTitlovi.dmg) | <!--mac-->0.4.12 · 2026-12-18<!--/mac--> | M-chip GPU (MLX): fast |

> Requires Google Chrome. Installation downloads about 1–3 GB (Python, libraries and the speech
> model); after that everything works offline, except downloading the audio of the videos themselves.

## Installation

**Windows**
1. Run `SrpskiTitlovi-Setup.exe`. If you see "Windows protected your PC", click
   **More info → Run anyway** (the installer is not signed with a paid certificate).
2. Wait until it finishes: the installer downloads everything it needs.
3. A guide opens: connect the extension to Chrome once (2 minutes).

**Mac**
1. Open `SrpskiTitlovi.dmg` and drag **Srpski titlovi** to Applications.
2. First launch: right-click the app → **Open** → **Open**
   (or System Settings → Privacy & Security → **Open Anyway**).
3. The icon appears in the menu bar and the guide for connecting the extension opens.

After installation the server starts with the system. Its icon is in the tray (Windows) or the menu bar (Mac):
it shows what is being recognized right now and opens the guide or the subtitles folder.

## How to use

1. Open a video (for example, on YouTube).
2. Click the extension icon → **Выбрать плеер** (Pick player), or press <kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>
   (<kbd>⌥ Option</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd> on a Mac), then click the video.
3. Subtitles appear in 10–30 seconds. Recognition starts at the current position
   and follows you when you seek.

Subtitle text can be selected and copied: double-click selects a word, triple-click the whole line.

If you pick a new video while another one is being recognized, the new one goes first and the
previous one is paused; it resumes by itself once the new one is done. Closing the tab with a video
also pauses its recognition (progress is kept); it continues when the video is opened again,
or via **Продолжить** (Continue) in the extension window, then even without an open tab.

The extension window lists videos with their recognition progress. Each has buttons to stop / continue,
**↻** to recognize the video again (if subtitles have gaps; it starts from where you are watching)
and **✕** to delete its subtitles completely; both ask for confirmation. There you also choose the alphabet
(Latin / Cyrillic) and the text size. **⏸ Пауза всего** (Pause all), or "Пауза распознавания" in the tray,
pauses all recognition, e.g. while you play a game. Finished subtitles are kept: they show up
instantly when you watch again, and unfinished recognition resumes after a restart where it stopped.

### Updates

Once a day the app checks GitHub for a new version and, when nothing is being recognized,
downloads and installs it silently (the installer is verified by SHA-256). In the tray menu:
**Проверить и обновить** (Check and update: finds a new version and installs it right away) and the
**Обновлять автоматически** (Update automatically) checkbox.
While an update is in progress the tray icon has a green dot and the menu shows the percentage; yellow means
a new version is available, red means an error (the error text is in the icon tooltip, "retry" in the menu).
The Chrome extension reloads itself when it sees a new version of the app.
After an update you get a notification "Srpski titlovi обновлён до версии 0.4.10" (updated to version …).

**Not supported:** DRM sites (Netflix etc.) and live streams.

---

## Development

### Layout

| Path | What it is |
|---|---|
| [`extension/`](extension/) | Chrome extension (MV3): picking the player, showing subtitles, popup |
| [`server/server.py`](server/server.py) | HTTP server on `127.0.0.1:8765`: yt-dlp downloads the audio, Whisper recognizes it |
| [`server/engines.py`](server/engines.py) | Engine choice: MLX (Mac), faster-whisper + CUDA (NVIDIA) or CPU |
| [`server/tray.py`](server/tray.py) | Tray / menu bar icon, autostart |
| [`guide.html`](guide.html) | Guide for connecting the extension |
| [`installer/`](installer/) | Inno Setup script (Windows), icon generator, release publishing |

Data (subtitles, logs) lives in `%LOCALAPPDATA%\SrpskiTitlovi` (Windows) or
`~/Library/Application Support/SrpskiTitlovi` (Mac).

### Running from source

```bash
cd server
uv sync --extra cuda      # Windows with NVIDIA; on a Mac or without NVIDIA just uv sync
uv run tray.py            # or uv run server.py: no icon, output to the console
```

Then `chrome://extensions` → **Developer mode** → **Load unpacked** → the `extension` folder.
After changing `extension/`, click ↻ on the extension card and reload the page with the video.

Override the model choice: `WHISPER_ENGINE=mlx|cuda|cpu`, `WHISPER_MODEL=<model>`.

### Tests

| What | Command | Where |
|---|---|---|
| Server (queue, pause, delete, restart, HTTP) | `cd server && uv run --with pytest pytest tests` | [`server/tests/`](server/tests/) |
| Extension: popup, background, page (jsdom) | `npm install && npm test` | [`tests/extension/`](tests/extension/) |
| In the browser: real Chromium with the extension | `npx playwright install chromium && npm run test:e2e` | [`tests/e2e/`](tests/e2e/) |

YouTube and Whisper are faked in the tests, so they run in seconds without internet or a GPU.
Browser tests need port 8765: quit the tray app before running them.
On GitHub the tests run on every push ([`tests.yml`](.github/workflows/tests.yml)), and the installers
are built only if the tests pass.

### Releasing installers

**Automatically (GitHub Actions).** Bump `version` in `extension/manifest.json` and push to `main`:
the [`release.yml`](.github/workflows/release.yml) workflow builds both installers on GitHub
runners (macOS on Apple Silicon and Windows) and commits them to `releases/` together with
`latest.json` and the version in this README. If the version has not changed, nothing is built.
Rebuild by hand: Actions → Release → Run workflow (`force`, platform choice).

**Manually**, on your own machine:

The scripts build an installer from the committed code, put it into [`releases/`](releases/),
update the version in the Download table and `releases/latest.json` (the app checks it for
updates) and push. The version comes from `extension/manifest.json`.

| Where | Command | Needs |
|---|---|---|
| Windows | `powershell -ExecutionPolicy Bypass -File release-windows.ps1` | `winget install JRSoftware.InnoSetup astral-sh.uv` |
| Mac | `./release-mac.sh` | nothing (uv is downloaded automatically) |

Flags: `-NoPush` / `--no-push`: don't push; `-Force` / `--force`: build with uncommitted changes.
Build only, without committing: `build-windows.ps1` / `build-mac.sh` → the `dist/` folder.

Commit messages are written in English (see [`CLAUDE.md`](CLAUDE.md)).
