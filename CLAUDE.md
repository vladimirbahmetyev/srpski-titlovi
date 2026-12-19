# Srpski titlovi

## Commits

English only, subject and body.

**Subject:** `<scope>: <summary>`, at most 72 characters, no trailing period.

- `<scope>` is the version for a commit that bumps it (`0.4.15: ...`), otherwise the area:
  `extension`, `server`, `tray`, `updater`, `installer`, `build-mac`, `build-windows`,
  `release`, `ci`, `tests`, `docs`, `skills`.
- `<summary>` is imperative and lowercase: `fix lost lines after a server restart`,
  not `Fixed ...` / `fixes ...`. Name the user-visible effect, not the file you touched.

**Body** (skip it for trivial changes): a blank line after the subject, wrapped at 72.

- Lead with why: the problem or symptom, then what changed. Not a file list; the diff shows that.
- Several changes: a `- ` bullet each.
- Back claims with numbers when you have them (`931 -> 990 lines`, `~80% slower`).
- Trailers (`Co-Authored-By: ...`) go last, after a blank line.

**Scope of a commit:** one logical change. A version bump ships in the same commit as the
change it releases; bump `extension/manifest.json`, `server/pyproject.toml` and `server/uv.lock`
together.

**Automated commits** keep fixed subjects so they are easy to filter:
`Installers X.Y.Z (Mac|Windows)` from `.github/workflows/release.yml` (one per platform),
`Mac installer X.Y.Z` from `release-mac.sh`, `Windows installer X.Y.Z` from `release-windows.ps1`.

Example:

```
0.4.11: keep subtitles after a server restart

The extension fetches lines by index (?from=N), but the server sorted
the list when a job finished and rebuilt it from disk in another order
after a restart, so indexes shifted and lines went missing.

- the in-memory list is append-only; only the copy on disk is sorted
- each job has an epoch; when it changes, the extension refetches

Co-Authored-By: ...
```

## README

- English; concise and factual, written for a user first and a contributor second.
  Order: what it is, Download, Install, Usage, How it works, Development.
  Testing and release steps live in CONTRIBUTING.md, not in the README.
- No marketing words, no emoji, no restating the obvious. Prefer a short list or table to prose.
- Name buttons by their English UI label in bold: **Pick player**.
- Keep the `<!--win-->` / `<!--mac-->` markers in the Download table: the release automation
  rewrites the version between them.
- Update it in the same commit when behavior, commands or requirements change.

## Language

- The app UI is bilingual, Russian and English, chosen by the system language (anything
  other than Russian falls back to English). Every user-facing string needs both:
  extension: `extension/i18n.js` (`T('key')`, `data-i18n` in popup.html);
  tray/server: `server/i18n.py` (`t("key")`; `SRPSKI_LANG=ru|en` overrides, tests pin `ru`);
  installers: `[CustomMessages]` in `installer/windows/setup.iss`, the launcher in `build-mac.sh`;
  guide.html holds both versions and shows one by the browser language.
- Code comments stay in Russian.
