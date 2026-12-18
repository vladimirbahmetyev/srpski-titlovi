# Srpski titlovi

## Git

- Commit messages are written in **English**: subject line and body.
  Keep the existing style: `0.4.13: short summary` for version bumps, otherwise
  `area: short summary` (e.g. `build-mac: ...`, `release: ...`).
- Automated commits follow the same rule: the release workflow
  (`.github/workflows/release.yml`) and `release-mac.sh` / `release-windows.ps1`
  commit as `Installers X.Y.Z (...)`.

## Language

- README.md and guide.html are in English. The app UI (extension, tray) is Russian:
  when docs name a button, quote the Russian label with an English gloss, e.g. "Выбрать плеер" (Pick player).
- Code comments stay in Russian.
