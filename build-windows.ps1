# Сборка установщика Windows: dist\SrpskiTitlovi-Setup.exe
# Нужны: Inno Setup 6 и uv (winget install JRSoftware.InnoSetup astral-sh.uv)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$stage = Join-Path $root 'build\stage'
$version = (Get-Content (Join-Path $root 'extension\manifest.json') -Raw | ConvertFrom-Json).version

Write-Host "Сборка Srpski titlovi $version"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force "$stage\server" | Out-Null

# что кладём в установщик
Copy-Item (Join-Path $root 'extension') "$stage\extension" -Recurse
Copy-Item (Join-Path $root 'guide.html') $stage
foreach ($f in 'server.py', 'engines.py', 'tray.py', 'updater.py', 'i18n.py', 'logs.py', 'export.py', 'video.py', 'pyproject.toml', 'uv.lock', '.python-version') {
  Copy-Item (Join-Path $root "server\$f") "$stage\server\$f"
}

# uv.exe — загрузчик Python и библиотек на компьютере пользователя
$uv = (Get-Command uv -ErrorAction Stop).Source
$uvReal = (Get-Item $uv).Target; if (-not $uvReal) { $uvReal = $uv }
Copy-Item $uvReal "$stage\uv.exe"

# иконка .ico из png расширения
# (через uv с временным Pillow — не нужен server\.venv, работает и в GitHub Actions)
& uv run --no-project --with pillow python -c "from PIL import Image; Image.open(r'$root\extension\icons\icon128.png').save(r'$stage\icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128)])"
if ($LASTEXITCODE) { throw 'Не удалось сделать icon.ico' }

# компиляция
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
  Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Не найден Inno Setup 6 (winget install JRSoftware.InnoSetup)' }
& $iscc /Q "/DAppVersion=$version" "/DStage=$stage" (Join-Path $root 'installer\windows\setup.iss')
if ($LASTEXITCODE) { throw "ISCC завершился с кодом $LASTEXITCODE" }

$out = Join-Path $root 'dist\SrpskiTitlovi-Setup.exe'
Write-Host ("Готово: {0} ({1:N1} МБ)" -f $out, ((Get-Item $out).Length / 1MB))
