#!/bin/bash
# Выпуск Mac-установщика: сборка -> releases/ -> README -> commit -> push
#   ./release-mac.sh            собрать и запушить
#   ./release-mac.sh --no-push  собрать и закоммитить, без push
#   ./release-mac.sh --force    собрать, даже если есть незакоммиченные правки
set -euo pipefail
cd "$(dirname "$0")"
PUSH=1; FORCE=0
for a in "$@"; do
  case "$a" in --no-push) PUSH=0 ;; --force) FORCE=1 ;; esac
done

# установщик должен соответствовать закоммиченному коду
DIRTY=$(git status --porcelain -- extension server installer guide.html build-mac.sh)
if [ -n "$DIRTY" ] && [ "$FORCE" = 0 ]; then
  echo "Есть незакоммиченные изменения в исходниках:"; echo "$DIRTY"
  echo "Сначала закоммитьте их (или запустите с --force)"; exit 1
fi

./build-mac.sh

VERSION=$(python3 -c "import json; print(json.load(open('extension/manifest.json'))['version'])")
mkdir -p releases
cp dist/SrpskiTitlovi.dmg releases/SrpskiTitlovi.dmg

# версия и дата в таблице README (между маркерами <!--mac-->…<!--/mac-->)
python3 - "$VERSION" <<'EOF'
import re, sys, datetime
p = "README.md"
s = open(p, encoding="utf-8").read()
s = re.sub(r"<!--mac-->.*?<!--/mac-->",
           f"<!--mac-->{sys.argv[1]} · {datetime.date.today()}<!--/mac-->", s)
open(p, "w", encoding="utf-8").write(s)
EOF

git add releases/SrpskiTitlovi.dmg README.md
git commit -m "Mac-установщик $VERSION"
if [ "$PUSH" = 1 ]; then
  git pull --rebase --autostash   # на случай, если с Windows уже запушили свой установщик
  git push
fi
echo "Готово: releases/SrpskiTitlovi.dmg ($VERSION)"
