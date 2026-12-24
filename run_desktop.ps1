# VoxForge masaüstünü kaynak koddan açar. Hiçbir şey indirmez.
#   .\run_desktop.ps1            pencere (Electron önbellekteyse), yoksa tarayıcı
#   .\run_desktop.ps1 -Browser   her zaman varsayılan tarayıcı
#   .\run_desktop.ps1 -Data D:\Deneme   ayrı bir veri klasörüyle
param([switch]$Browser, [string]$Data)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Ana Python ortamı (.venv) yok. docs/SETUP_WINDOWS.md içindeki adımları uygulayın.' }
if (-not (Test-Path 'desktop\dist\index.html')) {
    if (-not (Test-Path 'desktop\node_modules')) { throw 'Ekranlar derlenmemiş. docs/DESKTOP.md içindeki derleme adımlarını uygulayın.' }
    Push-Location desktop
    try { npx --offline vite build; if ($LASTEXITCODE) { throw 'Ekranlar derlenemedi.' } } finally { Pop-Location }
}
$shell = 'desktop\release\electron\electron.exe'
if (-not $Browser -and -not (Test-Path $shell)) {
    & $python -X utf8 scripts\desktop\package.py
    if ($LASTEXITCODE) { Write-Host 'Pencere hazırlanamadı, tarayıcıyla açılıyor.'; $Browser = $true }
}
if ($Browser) {
    $extra = if ($Data) { @('--data', $Data) } else { @() }
    & $python -X utf8 -m voxforge.api --browser @extra
} else {
    if ($Data) { $env:VOXFORGE_DATA = $Data }
    Start-Process -FilePath (Resolve-Path $shell) -ArgumentList "`"$(Join-Path $PSScriptRoot 'desktop')`""
}
