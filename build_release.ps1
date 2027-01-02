# Script dong goi ICTC Camera An Ninh AI thanh 01 file cai dat Windows duy nhat (Setup.exe) + SHA256
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$ver = & ".\.venv\Scripts\python.exe" -c "from app.version import APP_VERSION; print(APP_VERSION)"
Write-Host "==============================================================" -ForegroundColor Cyan
Write-Host "  DONG GOI ICTC CAMERA AN NINH AI v$ver (Single Setup.exe)    " -ForegroundColor Cyan
Write-Host "==============================================================" -ForegroundColor Cyan

# 1. Tao icon sac net da phan giai
& ".\.venv\Scripts\python.exe" build_icon.py

# 2. Dam bao pyinstaller co trong .venv
$hasPi = & ".\.venv\Scripts\python.exe" -c "import importlib.util; print(1 if importlib.util.find_spec('PyInstaller') else 0)"
if ($hasPi -ne "1") {
    & ".\.venv\Scripts\pip.exe" install -q pyinstaller
}

# 3. Build ung dung bang PyInstaller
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
    --collect-binaries cv2 `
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
    --hidden-import "serial.tools.list_ports" `
    desktop_app.py

Copy-Item ".env.example" "dist\ICTC_Camera_AnNinh\.env.example" -Force
Copy-Item "README.md" "dist\ICTC_Camera_AnNinh\README.md" -Force

# 4. Dong goi 01 file cai dat duy nhat bang Inno Setup 6 (ISCC.exe)
$isccCandidates = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    $cmd = Get-Command iscc -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}

if (-not $iscc) {
    throw "Khong tim thay Inno Setup 6 (ISCC.exe). Cai dat bang: winget install JRSoftware.InnoSetup"
}

Write-Host "[...] Dang dong goi 01 file cai dat duy nhat bang Inno Setup 6..." -ForegroundColor Yellow
& $iscc "/DAppVersion=$ver" "installer.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup bien dich that bai!" }

$setupFile = "dist\ICTC_Camera_AnNinh_Setup_v${ver}.exe"
$hash = (Get-FileHash $setupFile -Algorithm SHA256).Hash.ToLower()
"$hash  ICTC_Camera_AnNinh_Setup_v${ver}.exe" | Set-Content -Encoding ASCII "dist\checksums.txt"

$sizeMb = [math]::Round((Get-Item $setupFile).Length / 1MB, 1)
Write-Host "[HOAN TAT] File cai dat duy nhat: $setupFile ($sizeMb MB)" -ForegroundColor Green
Write-Host "[SHA-256]  $hash" -ForegroundColor DarkCyan
