# Srpski titlovi

## Git

- Commit messages are written in **English**: subject line and body.
  Keep the existing style: `0.4.13: short summary` for version bumps, otherwise
  `area: short summary` (e.g. `build-mac: ...`, `release: ...`).
- Automated commits follow the same rule: the release workflow
  (`.github/workflows/release.yml`) and `release-mac.sh` / `release-windows.ps1`
  commit as `Installers X.Y.Z (...)`.
- Code comments, UI strings and README stay in Russian.
