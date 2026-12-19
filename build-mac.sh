#!/bin/bash
# Сборка установщика для Mac (Apple Silicon): dist/SrpskiTitlovi.dmg
# Запускать на Mac: ./build-mac.sh   (нужен только интернет: uv скачается сам)
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
VERSION=$(python3 -c "import json; print(json.load(open('extension/manifest.json'))['version'])")
# промежуточная сборка во временной папке: если проект лежит в синхронизируемой iCloud папке
# (Desktop/Documents), File Provider вешает на .app xattr FinderInfo и ломает подпись
BUILD="$(mktemp -d -t srpski-build)"
trap 'rm -rf "$BUILD"' EXIT
APP="$BUILD/stage/Srpski titlovi.app"
RES="$APP/Contents/Resources"

echo "Сборка Srpski titlovi $VERSION для Mac"
mkdir -p "$RES/app/server" "$APP/Contents/MacOS"

# --- исходники
cp -R extension "$RES/app/extension"
cp guide.html "$RES/app/"
for f in server.py engines.py tray.py updater.py i18n.py logs.py export.py video.py pyproject.toml uv.lock .python-version; do
  cp "server/$f" "$RES/app/server/"
done

# --- uv (загрузчик Python и библиотек) под Apple Silicon
curl -LsSf https://github.com/astral-sh/uv/releases/latest/download/uv-aarch64-apple-darwin.tar.gz \
  | tar -xz -C "$BUILD"
cp "$BUILD/uv-aarch64-apple-darwin/uv" "$RES/uv"

# --- иконка .icns из installer/icon-1024.png
ICONSET="$BUILD/icon.iconset"; mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s installer/icon-1024.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) installer/icon-1024.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$RES/icon.icns"

# --- Info.plist: программа только в строке меню, без значка в Dock
cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Srpski titlovi</string>
  <key>CFBundleDisplayName</key><string>Srpski titlovi</string>
  <key>CFBundleIdentifier</key><string>com.srpskititlovi.app</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleExecutable</key><string>SrpskiTitlovi</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSArchitecturePriority</key><array><string>arm64</string></array>
  <key>LSUIElement</key><true/>
</dict></plist>
EOF

# --- запускалка: при первом запуске ставит Python и библиотеки, потом запускает трей
cat > "$APP/Contents/MacOS/SrpskiTitlovi" <<'EOF'
#!/bin/bash
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
DATA="$HOME/Library/Application Support/SrpskiTitlovi"
mkdir -p "$DATA"
export UV_PROJECT_ENVIRONMENT="$DATA/env"   # окружение вне .app: бандл остаётся неизменным
export SRPSKI_APP_BUNDLE="$(cd "$RES/../.." && pwd)"
LOG="$DATA/install.log"
# язык сообщений — по первому языку системы: русский или английский
if defaults read -g AppleLanguages 2>/dev/null | sed -n 2p | grep -Eqi '^[[:space:]]*"?ru'; then
  MSG_INSTALL="Скачиваю Python и компоненты (~1 ГБ). Это займёт несколько минут."
  MSG_FAIL="Не удалось установить компоненты. Проверьте интернет и запустите ещё раз.\n\nПодробности: ~/Library/Application Support/SrpskiTitlovi/install.log"
else
  MSG_INSTALL="Downloading Python and components (~1 GB). This takes a few minutes."
  MSG_FAIL="Could not install the components. Check the internet connection and start the app again.\n\nDetails: ~/Library/Application Support/SrpskiTitlovi/install.log"
fi

if [ ! -x "$DATA/env/bin/python" ]; then
  osascript -e "display notification \"$MSG_INSTALL\" with title \"Srpski titlovi\""
fi
# быстро, если всё уже стоит; после обновления программы доставит новое
if ! "$RES/uv" sync --project "$RES/app/server" --frozen >>"$LOG" 2>&1; then
  osascript -e "display alert \"Srpski titlovi\" message \"$MSG_FAIL\""
  exit 1
fi
# Python — отдельным процессом, не exec: иначе он работает «под именем» .app, а его файл
# лежит вне бандла, и macOS 26+ не показывает значок в строке меню (сцена NSStatusItem
# не создаётся). Запускалка сразу выходит, значок и сервер живут в python.
nohup "$DATA/env/bin/python" "$RES/app/server/tray.py" >>"$DATA/tray.log" 2>&1 &
disown
EOF
chmod +x "$APP/Contents/MacOS/SrpskiTitlovi"

# подпись «для себя» (без Apple Developer): без неё на Apple Silicon не запустится вовсе
# сначала снимаем xattr (FinderInfo, provenance и т.п.): с ними codesign отказывается подписывать
xattr -cr "$APP"
codesign --force --deep -s - "$APP"
codesign --verify --deep --strict "$APP"

# --- .dmg: программа + ярлык на «Программы» для перетаскивания
ln -s /Applications "$BUILD/stage/Applications"
mkdir -p dist
rm -f dist/SrpskiTitlovi.dmg
# hdiutil иногда сбоит с «Resource busy» (особенно на runner'ах GitHub) — до 3 попыток
for try in 1 2 3; do
  hdiutil create -volname "Srpski titlovi" -srcfolder "$BUILD/stage" -ov -format UDZO \
    dist/SrpskiTitlovi.dmg >/dev/null && break
  [ "$try" = 3 ] && { echo "hdiutil create не удался"; exit 1; }
  echo "hdiutil create: попытка $try не удалась, повторяю…"; sleep 10
done
echo "Готово: dist/SrpskiTitlovi.dmg ($(du -h dist/SrpskiTitlovi.dmg | cut -f1))"
