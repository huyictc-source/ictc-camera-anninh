# Script dong goi ICTC Camera An Ninh AI thanh ung dung Windows (.exe + .zip Release)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$ver = & ".\.venv\Scripts\python.exe" -c "from app.version import APP_VERSION; print(APP_VERSION)"
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  DONG GOI ICTC CAMERA AN NINH AI v$ver (Windows x64)     " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Tao icon sac net da phan giai
& ".\.venv\Scripts\python.exe" build_icon.py

# 2. Dam bao pyinstaller co trong .venv
$hasPi = & ".\.venv\Scripts\python.exe" -c "import importlib.util; print(1 if importlib.util.find_spec('PyInstaller') else 0)"
if ($hasPi -ne "1") {
    Write-Host "[...] Dang cai dat PyInstaller vao .venv..." -ForegroundColor Yellow
    & ".\.venv\Scripts\pip.exe" install -q pyinstaller
}

# 3. Build ung dung bang PyInstaller (--onedir khoi dong nhanh, it bao gia AV)
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist\ICTC_Camera_AnNinh") { Remove-Item -Recurse -Force "dist\ICTC_Camera_AnNinh" }

Write-Host "[...] Dang bien dich ICTC_Camera_AnNinh.exe ..." -ForegroundColor Yellow
& ".\.venv\Scripts\python.exe" -m PyInstaller `
    --noconfirm `
    --clean `
    --onedir `
    --noconsole `
    --name "ICTC_Camera_AnNinh" `
    --icon "assets\ictc_cam.ico" `
    --add-data "web;web" `
    --add-data "assets;assets" `
    --collect-data cv2 `
    --hidden-import "uvicorn.logging" `
    --hidden-import "uvicorn.loops" `
    --hidden-import "uvicorn.loops.auto" `
    --hidden-import "uvicorn.protocols" `
    --hidden-import "uvicorn.protocols.http" `
    --hidden-import "uvicorn.protocols.http.auto" `
    --hidden-import "uvicorn.protocols.websockets" `
    --hidden-import "uvicorn.protocols.websockets.auto" `
    --hidden-import "uvicorn.lifespan" `
    --hidden-import "uvicorn.lifespan.on" `
    --hidden-import "pystray._win32" `
    desktop_app.py

Copy-Item ".env.example" "dist\ICTC_Camera_AnNinh\.env.example" -Force
Copy-Item "README.md" "dist\ICTC_Camera_AnNinh\README.md" -Force

# 4. Nen thanh goi phat hanh Portable ZIP
$zipName = "ICTC_Camera_AnNinh_v${ver}_Windows_x64.zip"
$zipPath = "dist\$zipName"
if (Test-Path $zipPath) { Remove-Item -Force $zipPath }
Compress-Archive -Path "dist\ICTC_Camera_AnNinh\*" -DestinationPath $zipPath -CompressionLevel Optimal

$sizeMb = [math]::Round((Get-Item $zipPath).Length / 1MB, 1)
Write-Host "[HOAN TAT] Goi phat hanh: $zipPath ($sizeMb MB)" -ForegroundColor Green
