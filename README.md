<p align="center">
  <img src="installer/icon-1024.png" width="96" alt="">
</p>

<h1 align="center">Srpski titlovi</h1>

<p align="center">
  Serbian subtitles for any video in Chrome, generated on your machine with Whisper.
</p>

<p align="center">
  <a href="https://github.com/vladimirbahmetyev/srpski-titlovi/actions/workflows/tests.yml"><img src="https://github.com/vladimirbahmetyev/srpski-titlovi/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <a href="https://github.com/vladimirbahmetyev/srpski-titlovi/actions/workflows/release.yml"><img src="https://github.com/vladimirbahmetyev/srpski-titlovi/actions/workflows/release.yml/badge.svg" alt="Release"></a>
</p>

Pick a video player on any page and subtitles appear on top of it within seconds, starting
from where you are watching. Recognition runs locally: no cloud, no account, no subscription.

## Download

| Platform | Installer | Version | Acceleration |
|---|---|---|---|
| Windows 10/11, x64 | [SrpskiTitlovi-Setup.exe](https://github.com/vladimirbahmetyev/srpski-titlovi/raw/main/releases/SrpskiTitlovi-Setup.exe) | <!--win-->0.4.12 · 2026-12-18<!--/win--> | NVIDIA CUDA, CPU fallback |
| macOS 13+, Apple Silicon | [SrpskiTitlovi.dmg](https://github.com/vladimirbahmetyev/srpski-titlovi/raw/main/releases/SrpskiTitlovi.dmg) | <!--mac-->0.4.14 · 2026-12-18<!--/mac--> | Apple GPU (MLX) |

Requires Google Chrome. The first launch downloads 1–3 GB (Python runtime, libraries,
speech model); after that only the audio of the videos you watch is fetched.

## Install

**Windows.** Run the installer. SmartScreen may warn about an unsigned app:
**More info → Run anyway**.

**macOS.** Drag the app to Applications. On first launch, right-click it → **Open**
(or System Settings → Privacy & Security → **Open Anyway**).

Both then open a short guide for loading the Chrome extension, a one-time step.
The app starts with the system and lives in the tray / menu bar.

## Usage

Open a video, click the extension icon → **Pick player** (or
<kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>, <kbd>⌥</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd> on macOS)
and click the player. The first lines appear in 10–30 seconds.

- **Follows playback.** Recognition starts at the current position and jumps with seeks.
- **Queue.** A newly picked video goes first; others pause and resume on their own.
  Closing a tab pauses its video; **Continue** in the popup resumes it in the background.
- **Library.** Finished subtitles are cached and load instantly on rewatch; unfinished work
  resumes after a restart. Per video, **↻** re-recognizes from the current position and
  **✕** deletes. **⏸ Pause all** stops all recognition, e.g. while gaming.
- **Display.** Latin or Cyrillic script, adjustable size, selectable and copyable text.
- **Updates.** Checked daily, installed silently when idle, verified by SHA-256.
  Manual check: **Check and update** in the tray menu.
- **Language.** The UI follows the system language: English or Russian.

Not supported: DRM-protected sites (Netflix etc.) and live streams.

## How it works

```
Chrome tab ── extension ──► 127.0.0.1:8765 ──► yt-dlp ──► Whisper ──► segments
    ▲                                                                    │
    └──────────────────────────── polling ◄──────────────────────────────┘
```

The extension resolves the video URL from the player and polls the local server for new
segments. The server downloads the audio with yt-dlp and transcribes it in 90-second chunks
from the playback position, using mlx-whisper on Apple Silicon and faster-whisper elsewhere.
Whisper's known failure modes are handled explicitly: words stretched over several seconds
are dropped and re-transcribed, and silent gaps longer than 8 s are re-checked in 15-second
pieces with stock hallucinations filtered out. Segments and progress are persisted, so jobs
survive restarts.

## Development

### Layout

| Path | Contents |
|---|---|
| [`extension/`](extension/) | Chrome extension (MV3): player picker, overlay, popup, background worker |
| [`server/server.py`](server/server.py) | HTTP API, job queue, download and transcription pipeline |
| [`server/engines.py`](server/engines.py) | Engine selection: MLX, CUDA or CPU |
| [`server/tray.py`](server/tray.py), [`updater.py`](server/updater.py) | Tray app, autostart, self-update |
| [`installer/`](installer/) | Inno Setup script, icons, release publishing |
| [`tests/`](tests/), [`server/tests/`](server/tests/) | Extension, browser and server tests |

User data lives in `%LOCALAPPDATA%\SrpskiTitlovi` (Windows) or
`~/Library/Application Support/SrpskiTitlovi` (macOS).

### Run from source

```bash
cd server
uv sync                  # add --extra cuda on Windows with an NVIDIA GPU
uv run tray.py           # or: uv run server.py (no tray, logs to the console)
```

Load `extension/` via `chrome://extensions` → **Developer mode** → **Load unpacked**.
Override the engine with `WHISPER_ENGINE=mlx|cuda|cpu` and `WHISPER_MODEL=<name>`,
the UI language with `SRPSKI_LANG=ru|en`.

### Test

```bash
cd server && uv run --with pytest pytest tests       # server: API, queue, persistence
npm install && npm test                              # extension: popup, content, background (jsdom)
npx playwright install chromium && npm run test:e2e  # real Chromium with the extension
```

YouTube and Whisper are faked, so the suites run offline in seconds. The browser suite
needs port 8765: quit the tray app first. CI runs all three on every code push.

### Release

Bump `version` in `extension/manifest.json` and push to `main`.
[`release.yml`](.github/workflows/release.yml) runs the tests, builds both installers,
publishes them to [`releases/`](releases/) and updates `releases/latest.json`
(the update feed) and the table above. Re-run manually via Actions → Release → Run workflow.

To build locally instead: `./release-mac.sh` or `release-windows.ps1` (needs Inno Setup and uv).
Both build from committed code and push; `--no-push` / `-NoPush` skips the push.
`build-mac.sh` / `build-windows.ps1` only build into `dist/`.

Commit conventions: [`CLAUDE.md`](CLAUDE.md#commits).
