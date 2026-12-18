# Выпуск Windows-установщика: сборка -> releases/ -> README -> commit -> push
#   .\release-windows.ps1            собрать и запушить
#   .\release-windows.ps1 -NoPush    собрать и закоммитить, без push
#   .\release-windows.ps1 -Force     собрать, даже если есть незакоммиченные правки
param([switch]$NoPush, [switch]$Force)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# установщик должен соответствовать закоммиченному коду
$dirty = git status --porcelain -- extension server installer guide.html build-windows.ps1
if ($dirty -and -not $Force) {
  Write-Host "Есть незакоммиченные изменения в исходниках:" -ForegroundColor Yellow
  $dirty | ForEach-Object { Write-Host "  $_" }
  throw 'Сначала закоммитьте их (или запустите с -Force)'
}

& "$PSScriptRoot\build-windows.ps1"
if ($LASTEXITCODE) { throw 'Сборка не удалась' }

$version = (Get-Content 'extension\manifest.json' -Raw | ConvertFrom-Json).version
New-Item -ItemType Directory -Force releases | Out-Null
Copy-Item 'dist\SrpskiTitlovi-Setup.exe' 'releases\SrpskiTitlovi-Setup.exe' -Force

# версия и дата в таблице README (между маркерами <!--win-->…<!--/win-->)
$date = Get-Date -Format 'yyyy-MM-dd'
$readme = [IO.File]::ReadAllText("$PSScriptRoot\README.md")
$readme = [regex]::Replace($readme, '<!--win-->.*?<!--/win-->', "<!--win-->$version · $date<!--/win-->")
[IO.File]::WriteAllText("$PSScriptRoot\README.md", $readme, (New-Object Text.UTF8Encoding $false))

git add releases/SrpskiTitlovi-Setup.exe README.md
git commit -m "Windows-установщик $version"
if ($LASTEXITCODE) { throw 'git commit не удался' }
if (-not $NoPush) {
  git pull --rebase --autostash    # на случай, если с Mac уже запушили свой установщик
  git push
}
Write-Host "Готово: releases/SrpskiTitlovi-Setup.exe ($version)" -ForegroundColor Green
