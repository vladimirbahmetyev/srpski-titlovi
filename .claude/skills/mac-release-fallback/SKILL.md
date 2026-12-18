---
name: mac-release-fallback
description: On this Mac, check whether GitHub Actions failed to publish the Mac installer for the latest version (the macOS job was cancelled, timed out or failed, or the Release run never started) and, if so, build and publish it locally with release-mac.sh. Use after pushing a version bump, when asked whether the release built, or when asked to "build locally if GitHub didn't".
---

# Mac release fallback

GitHub's macOS runners are flaky for this repo: the `mac` job of the Release workflow is
sometimes cancelled or times out, and a force push may not start a run at all. When that
happens the Mac installer for the new version is never published. This skill detects that
and publishes the Mac installer from this machine instead.

Only the Mac installer can be built here. A missing Windows installer is reported to the
user, not built (it needs `release-windows.ps1` on Windows, or a re-run of the workflow).

## Steps

1. Run the check from the repo root:

   ```bash
   python3 .claude/skills/mac-release-fallback/check.py
   ```

   It fetches `origin/main` and compares the version in `extension/manifest.json` with the
   Mac entry of `releases/latest.json`, then looks at the Release runs for that version.
   The last line of output is the decision:

   - `OK` (exit 0): the Mac installer is published. Report and stop.
   - `WAIT` (exit 10): a run is in progress, or the push is under 15 minutes old. Do not
     build: a local build racing the CI publish is pointless. Tell the user, and check again
     later if asked to keep watching.
   - `BUILD` (exit 20): the Mac build did not get published. Continue with step 2.
   - exit 1: the GitHub API was unavailable (the anonymous limit is 60 requests an hour).
     Say so; do not build on a guess.

2. Before building, make sure the local tree is `origin/main`:
   `git status --short` must show no changes under `extension server installer guide.html
   build-mac.sh`, and `git pull --rebase` must succeed. If the working tree has
   uncommitted work, ask the user before stashing or committing anything.

3. Build and publish:

   ```bash
   ./release-mac.sh
   ```

   It builds `dist/SrpskiTitlovi.dmg` (in a temp folder outside iCloud, ad-hoc signed and
   verified), copies it to `releases/`, updates the Mac entry of `releases/latest.json` and
   the `<!--mac-->` marker in README.md, commits `Mac installer X.Y.Z` and pushes. Takes
   about a minute.

4. Verify the published file: the SHA-256 of
   `https://github.com/<owner>/<repo>/raw/main/releases/SrpskiTitlovi.dmg` must equal
   `mac.sha256` in `releases/latest.json`. raw.githubusercontent.com may serve the old
   `latest.json` for a few minutes; that is CDN caching, not a failure.

5. Optionally update the app installed on this Mac (only if the user asks, or asked for
   "update this Mac"): `POST http://127.0.0.1:8765/shutdown`, mount the DMG, `ditto` the
   app over `/Applications/Srpski titlovi.app`, `open` it, and confirm `/health` reports the
   new version.

6. Report: which version was published, why GitHub did not (from the check output), and
   whether the Windows installer is still behind.
