# Builds dist\notype-windows-x64.zip (+ optional Inno Setup installer if iscc is available).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

cargo build --release
if ($LASTEXITCODE -ne 0) { throw "cargo build failed" }

New-Item -ItemType Directory -Force dist | Out-Null
Copy-Item target\release\notype-windows.exe dist\ -Force
Copy-Item README.md dist\ -Force
Compress-Archive -Path dist\notype-windows.exe, dist\README.md `
    -DestinationPath dist\notype-windows-x64.zip -Force
Write-Host "Wrote dist\notype-windows-x64.zip"

if (Get-Command iscc -ErrorAction SilentlyContinue) {
    iscc packaging\notype-windows.iss
    Write-Host "Inno Setup installer written to dist\"
} else {
    Write-Host "iscc not found; skipping optional Inno Setup installer."
}
