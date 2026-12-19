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
| Windows 10/11, x64 | [SrpskiTitlovi-Setup.exe](https://github.com/vladimirbahmetyev/srpski-titlovi/raw/main/releases/SrpskiTitlovi-Setup.exe) | <!--win-->0.4.18 · 2026-12-19<!--/win--> | NVIDIA CUDA, CPU fallback |
| macOS 13+, Apple Silicon | [SrpskiTitlovi.dmg](https://github.com/vladimirbahmetyev/srpski-titlovi/raw/main/releases/SrpskiTitlovi.dmg) | <!--mac-->0.4.18 · 2026-12-19<!--/mac--> | Apple GPU (MLX) |

Requires Google Chrome. The first launch downloads 1–3 GB (Python runtime, libraries,
speech model); after that only the audio of the videos you watch is fetched.

## Install

**Windows.** Run the installer. SmartScreen may warn about an unsigned app:
**More info → Run anyway**.

**macOS.** Drag the app to Applications. On first launch, right-click it → **Open**
(or System Settings → Privacy & Security → **Open Anyway**).

Both then open the app page with a short guide for loading the Chrome extension,
a one-time step. The app starts with the system and lives in the tray / menu bar.

## Usage

Open a video, click the extension icon → **Pick player** (or
<kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>, <kbd>⌥</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd> on macOS)
and click the player. The first lines appear in 10–30 seconds.

- **Follows playback.** Recognition starts at the current position and jumps with seeks.
- **Queue.** A newly picked video goes first; others pause and resume on their own.
  Closing a tab pauses its video; **Continue** in the popup resumes it in the background.
- **App page.** `http://127.0.0.1:8765/` opens at startup and from **Open Srpski titlovi**
  in the tray menu: server state, all videos with progress and the same actions as the popup,
  and the connection guide. Turn off **Open the page at startup** in the tray menu to skip it.
  Starting the app again while it runs only opens this page.
- **PDF.** **PDF** next to a video on the app page downloads its subtitles as whole sentences
  with timestamps (each linked to that moment of the video), in Latin or Cyrillic script. **Open the app page ↗**
  in the popup opens the page.
- **SRT and video.** **SRT** downloads the subtitle file; players such as VLC load it next to
  the video. **MKV** / **MP4** downloads the video (up to 1080p, H.264) with two subtitle
  tracks, Latinica and Ћирилица, not burned in and without re-encoding, to
  Videos › Srpski titlovi (Movies on macOS); **Show** opens it there. Use **MKV** for Windows
  Media Player (it shows embedded subtitles only in MKV), VLC and Android, **MP4** for iPhone
  and Mac. An MP4 also gets `<name>.srt` and `<name>.sr-Cyrl.srt` next to it for Windows.
- **Videos on this computer.** **＋ Video from this computer** on the app page opens a file
  picker; the file is recognized in place, without copying, and resumes after a restart.
  Its video goes next to the original as `<name> (titlovi).mkv` or `.mp4` (MKV when the
  codecs do not fit MP4).
- **Library.** Finished subtitles are cached and load instantly on rewatch; unfinished work
  resumes after a restart. Per video, **↻** re-recognizes from the current position and
  **✕** deletes. **⏸ Pause all** stops all recognition, e.g. while gaming.
- **Display.** Latin or Cyrillic script, adjustable size, selectable and copyable text.
- **Updates.** Checked daily, installed silently when idle, verified by SHA-256.
  Manual check: **Check and update** in the tray menu.
- **Language.** The UI follows the system language: English or Russian. The app page has
  an **RU / EN** switch; PDF labels follow it.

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

The tray app runs under a small supervisor process. If the app crashes, including native
crashes in CUDA or ctranslate2 that `try`/`except` cannot catch, the supervisor restarts it
and the tray shows a notice. A video that crashed the app twice is marked as an error
instead of being retried. After 5 crashes in 10 minutes the supervisor stops and shows a
message.

## Development

### Layout

| Path | Contents |
|---|---|
| [`extension/`](extension/) | Chrome extension (MV3): player picker, overlay, popup, background worker |
| [`server/server.py`](server/server.py) | HTTP API, job queue, download and transcription pipeline |
| [`server/engines.py`](server/engines.py) | Engine selection: MLX, CUDA or CPU |
| [`server/tray.py`](server/tray.py), [`updater.py`](server/updater.py) | Tray app, supervisor, autostart, self-update |
| [`server/logs.py`](server/logs.py) | Event and error log, crash traces |
| [`installer/`](installer/) | Inno Setup script, icons, release publishing |
| [`tests/`](tests/), [`server/tests/`](server/tests/) | Extension, browser and server tests |

User data lives in `%LOCALAPPDATA%\SrpskiTitlovi` (Windows) or
`~/Library/Application Support/SrpskiTitlovi` (macOS):

| File | Contents |
|---|---|
| `server.log` | Timestamped events and errors with tracebacks, including native library output; rotated at 5 MB |
| `crash.log` | Stack traces of all threads on a native crash |
| `cache/` | Subtitles and downloaded audio |

### Run from source

```bash
cd server
uv sync                  # add --extra cuda on Windows with an NVIDIA GPU
uv run tray.py           # or: uv run server.py (no tray, logs to the console)
```

On Windows a source run adds a **Srpski titlovi (dev)** Start menu shortcut to start it again.

Load `extension/` via `chrome://extensions` → **Developer mode** → **Load unpacked**.
Override the engine with `WHISPER_ENGINE=mlx|cuda|cpu` and `WHISPER_MODEL=<name>`,
the UI language with `SRPSKI_LANG=ru|en`.

Testing, releases and commit conventions: [`CONTRIBUTING.md`](CONTRIBUTING.md).
