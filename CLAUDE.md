# Srpski titlovi

## Git

- Commit messages are written in **English**: subject line and body.
  Keep the existing style: `0.4.13: short summary` for version bumps, otherwise
  `area: short summary` (e.g. `build-mac: ...`, `release: ...`).
- Automated commits follow the same rule: the release workflow
  (`.github/workflows/release.yml`) and `release-mac.sh` / `release-windows.ps1`
  commit as `Installers X.Y.Z (...)`.

## Language

- README.md is in English; when it names a button, use the English UI label, e.g. **Pick player**.
- The app UI is bilingual, Russian and English, chosen by the system language (anything
  other than Russian falls back to English). Every user-facing string needs both:
  extension: `extension/i18n.js` (`T('key')`, `data-i18n` in popup.html);
  tray/server: `server/i18n.py` (`t("key")`; `SRPSKI_LANG=ru|en` overrides, tests pin `ru`);
  installers: `[CustomMessages]` in `installer/windows/setup.iss`, the launcher in `build-mac.sh`;
  guide.html holds both versions and shows one by the browser language.
- Code comments stay in Russian.
