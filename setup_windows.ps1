# Script cai dat tu dong du an ICTC Camera An Ninh 2.0 tai D:\Du_an\ICTC_camera_anninh
$ErrorActionPreference = "Stop"
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  ICTC CAMERA AN NINH 2.0 - KHOI TAO MOI TRUONG WINDOWS   " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

Set-Location -Path $PSScriptRoot

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[OK] Da tao file cau hinh .env mac dinh." -ForegroundColor Green
}

New-Item -ItemType Directory -Force -Path "data\known_faces" | Out-Null
New-Item -ItemType Directory -Force -Path "data\snapshots" | Out-Null
New-Item -ItemType Directory -Force -Path "data\models" | Out-Null
New-Item -ItemType Directory -Force -Path "data\tts_cache" | Out-Null
New-Item -ItemType Directory -Force -Path "assets" | Out-Null
Write-Host "[OK] Da khoi tao cau truc thu muc du lieu." -ForegroundColor Green

if (-not (Test-Path ".venv")) {
    Write-Host "[...] Dang tao moi truong ao Python (.venv)..." -ForegroundColor Yellow
    python -m venv .venv
}

Write-Host "[...] Dang cai dat cac thu vien cot loi (FastAPI, OpenCV, TTS, Desktop)..." -ForegroundColor Yellow
& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv\Scripts\pip.exe" install fastapi "uvicorn[standard]" "opencv-python>=4.10,<5.0" "numpy<2.3" Pillow requests python-multipart pydantic python-dotenv edge-tts pystray pywebview

Write-Host ""
Write-Host "Ban co muon cai luon bo AI nang cao (InsightFace + YOLO + ONNX) ngay bay gio khong?" -ForegroundColor Cyan
Write-Host "(Neu chua cai, he thong van chay muot o che do OpenCV Fallback va nang cap sau)" -ForegroundColor DarkGray
$installAI = Read-Host "Nhap Y de cai ngay hoac N de bo qua (Y/N)"
if ($installAI -eq "Y" -or $installAI -eq "y") {
    & ".\.venv\Scripts\pip.exe" install onnxruntime ultralytics insightface
}

Write-Host ""
Write-Host "[HOAN TAT] Chay file run_app.bat de khoi dong ICTC AI Command Center 2.0!" -ForegroundColor Green
