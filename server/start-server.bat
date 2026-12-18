@echo off
chcp 65001 >nul
rem Запуск локального сервера субтитров. Первый запуск сам создаст окружение.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist .venv\Scripts\python.exe (
  echo Создаю окружение Python...
  python -m venv .venv || goto :err
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt || goto :err
)
rem yt-dlp часто обновляют под изменения YouTube
.venv\Scripts\python -m pip install -q --upgrade "yt-dlp[default]"
.venv\Scripts\python server.py --preload
pause
exit /b

:err
echo Ошибка установки.
pause
