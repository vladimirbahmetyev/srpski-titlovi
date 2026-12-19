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
[`release.yml`](.github/workflows/release.yml) runs the tests, builds both installers,
publishes them to [`releases/`](releases/) and updates `releases/latest.json`
(the update feed) and the Download table in README. Re-run manually via Actions → Release → Run workflow.

To build locally instead: `./release-mac.sh` or `release-windows.ps1` (needs Inno Setup and uv).
Both build from committed code and push; `--no-push` / `-NoPush` skips the push.
`build-mac.sh` / `build-windows.ps1` only build into `dist/`.

## Commits

See [`CLAUDE.md`](CLAUDE.md#commits).
