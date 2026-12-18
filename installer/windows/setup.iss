; Установщик Srpski titlovi для Windows (Inno Setup 6).
; Собирается скриптом build-windows.ps1 из корня репозитория — он готовит папку stage.

#define AppName "Srpski titlovi"
#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif
#ifndef Stage
  #define Stage "..\..\build\stage"
#endif

[Setup]
AppId={{6C1E2D7B-3B7A-4F2E-9C51-5A1F0D3E7B21}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Vladimir
DefaultDirName={localappdata}\Programs\SrpskiTitlovi
DisableDirPage=yes
DisableProgramGroupPage=yes
; ставим только для текущего пользователя: не нужны права администратора
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=SrpskiTitlovi-Setup
SetupIconFile={#Stage}\icon.ico
UninstallDisplayIcon={app}\icon.ico
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; uv хранит Python за junction-ссылкой; защита Inno Setup от junction мешает ему (и наследовалась дочерними процессами)
RedirectionGuard=no

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Messages]
ru.FinishedLabel=Готово! Сервер субтитров запущен — его значок в трее рядом с часами.%n%nОсталось один раз подключить расширение к Chrome: инструкция откроется сейчас.

[Tasks]
Name: "desktopicon"; Description: "Ярлык на рабочем столе"; Flags: unchecked
Name: "autostart"; Description: "Запускать вместе с Windows (рекомендуется)"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\server\.venv\Scripts\pythonw.exe"; \
  Parameters: """{app}\server\tray.py"""; WorkingDir: "{app}\server"; IconFilename: "{app}\icon.ico"
Name: "{userprograms}\{#AppName} — как подключить к Chrome"; Filename: "{app}\guide.html"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\server\.venv\Scripts\pythonw.exe"; \
  Parameters: """{app}\server\tray.py"""; WorkingDir: "{app}\server"; IconFilename: "{app}\icon.ico"; \
  Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
  ValueName: "SrpskiTitlovi"; ValueData: """{app}\server\.venv\Scripts\pythonw.exe"" ""{app}\server\tray.py"""; \
  Flags: uninsdeletevalue; Tasks: autostart

[Run]
; 1. Python и библиотеки (uv скачивает сам). CUDA — только если есть видеокарта NVIDIA.
Filename: "{cmd}"; Parameters: "/c """"{app}\uv.exe"" sync --project ""{app}\server"" --frozen --extra cuda >> ""{app}\install.log"" 2>&1"""; \
  WorkingDir: "{app}\server"; Flags: runhidden waituntilterminated; Check: HasNvidia; \
  StatusMsg: "Скачиваю Python и компоненты для видеокарты NVIDIA (около 2 ГБ)…"
Filename: "{cmd}"; Parameters: "/c """"{app}\uv.exe"" sync --project ""{app}\server"" --frozen >> ""{app}\install.log"" 2>&1"""; \
  WorkingDir: "{app}\server"; Flags: runhidden waituntilterminated; Check: not HasNvidia; \
  StatusMsg: "Скачиваю Python и компоненты (около 500 МБ)…"
; 2. Модель распознавания — сразу, чтобы первое видео не ждало
Filename: "{cmd}"; Parameters: "/c """"{app}\server\.venv\Scripts\python.exe"" -c ""import server; server.get_model()"" >> ""{app}\install.log"" 2>&1"""; \
  WorkingDir: "{app}\server"; Flags: runhidden waituntilterminated; \
  StatusMsg: "Скачиваю модель распознавания речи (до 3 ГБ, может занять несколько минут)…"
; 3. Тихое обновление из трея (/SILENT): запустить программу снова, без вопросов;
;    --just-updated — показать уведомление «обновлено»
Filename: "{app}\server\.venv\Scripts\pythonw.exe"; Parameters: """{app}\server\tray.py"" --just-updated"; \
  WorkingDir: "{app}\server"; Flags: nowait; Check: WizardSilent
; 4. Запуск и инструкция (обычная установка)
Filename: "{app}\server\.venv\Scripts\pythonw.exe"; Parameters: """{app}\server\tray.py"""; \
  WorkingDir: "{app}\server"; Flags: postinstall nowait skipifsilent; Description: "Запустить {#AppName}"
Filename: "{app}\guide.html"; Flags: postinstall shellexec skipifsilent; \
  Description: "Открыть инструкцию по подключению к Chrome"

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""try {{ Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/shutdown -ContentType application/json -Body '{{}' -TimeoutSec 3 } catch {{}"""; \
  Flags: runhidden; RunOnceId: "StopServer"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\server\.venv"
Type: filesandordirs; Name: "{app}\server\__pycache__"
Type: files; Name: "{app}\install.log"

[Code]
function HasNvidia: Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\nvidia-smi.exe'));
end;

// перед обновлением — выключить запущенную версию, иначе файлы окружения заняты
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec('powershell.exe',
    '-NoProfile -Command "try { Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/shutdown -ContentType application/json -Body ''{}'' -TimeoutSec 3 } catch {}"',
    '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1500);
  Result := '';
end;

// автозапуск мог включить сам трей (галочка в меню) — убрать его при удалении в любом случае
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'SrpskiTitlovi');
end;
