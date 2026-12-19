# Contributing

Setup and project layout: [README → Development](README.md#development).

## Test

```bash
cd server && uv run --with pytest --with pypdf pytest tests   # server: API, queue, persistence, PDF
npm install && npm test                              # extension: popup, content, background (jsdom)
npx playwright install chromium && npm run test:e2e  # real Chromium with the extension
```

YouTube and Whisper are faked, so the suites run offline in seconds. The browser suite
needs port 8765: quit the tray app first. CI runs all three on every code push.

## Release

Bump `version` in `extension/manifest.json` and push to `main`.
[`release.yml`](.github/workflows/release.yml) runs the tests, then builds the Mac and
Windows installers independently: each one is published to [`releases/`](releases/), with
`releases/latest.json` (the update feed) and the Download table in README, as soon as it is
built, without waiting for the other. macOS runners can sit in the queue for a long time;
the Mac build has a 5-hour limit and 3 attempts, Windows 90 minutes and 2. A newer version
cancels the build of an older one. Re-run manually via Actions → Release → Run workflow
(**platforms**: `mac` or `windows` rebuilds one).

To build locally instead: `./release-mac.sh` or `release-windows.ps1` (needs Inno Setup and uv).
Both build from committed code and push; `--no-push` / `-NoPush` skips the push.
`build-mac.sh` / `build-windows.ps1` only build into `dist/`.

## Commits

See [`CLAUDE.md`](CLAUDE.md#commits).
