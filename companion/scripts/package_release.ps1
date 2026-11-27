param(
    [string]$OutDir = ""
)

$ErrorActionPreference = "Stop"
$CompanionDir = Split-Path -Parent $PSScriptRoot
$RootDir = Split-Path -Parent $CompanionDir
if (-not $OutDir) {
    $OutDir = Join-Path $RootDir "release"
}
$StageDir = Join-Path $OutDir "AntigravityRemote"
$ZipPath = Join-Path $OutDir "AntigravityRemote-win64.zip"

Write-Host "Building production mobile PWA..." -ForegroundColor Cyan
Push-Location (Join-Path $RootDir "mobile")
try {
    npm install
    npm run build
} finally {
    Pop-Location
}

if (Test-Path $StageDir) { Remove-Item $StageDir -Recurse -Force }
if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
New-Item -ItemType Directory -Path $StageDir -Force | Out-Null

# Copy clean root files
Copy-Item (Join-Path $RootDir "setup.ps1") $StageDir
Copy-Item (Join-Path $RootDir "start.ps1") $StageDir
if (Test-Path (Join-Path $RootDir "README.md")) { Copy-Item (Join-Path $RootDir "README.md") $StageDir }
if (Test-Path (Join-Path $RootDir ".gitignore")) { Copy-Item (Join-Path $RootDir ".gitignore") $StageDir }

# Copy companion without .venv, data, certs, __pycache__
$CompStage = Join-Path $StageDir "companion"
New-Item -ItemType Directory -Path $CompStage -Force | Out-Null
Copy-Item (Join-Path $CompanionDir "requirements.txt") $CompStage
Copy-Item (Join-Path $CompanionDir "app") (Join-Path $CompStage "app") -Recurse
Copy-Item (Join-Path $CompanionDir "scripts") (Join-Path $CompStage "scripts") -Recurse
Copy-Item (Join-Path $CompanionDir "tests") (Join-Path $CompStage "tests") -Recurse
Get-ChildItem -Recurse -Directory $CompStage | Where-Object { $_.Name -in @("__pycache__", ".pytest_cache") } | Remove-Item -Recurse -Force

# Copy mobile with pre-built dist (no node_modules needed by end-users)
$MobStage = Join-Path $StageDir "mobile"
New-Item -ItemType Directory -Path $MobStage -Force | Out-Null
foreach ($f in @("package.json", "index.html", "tsconfig.json", "vite.config.ts")) {
    $p = Join-Path $RootDir "mobile\$f"
    if (Test-Path $p) { Copy-Item $p $MobStage }
}
Copy-Item (Join-Path $RootDir "mobile\src") (Join-Path $MobStage "src") -Recurse
if (Test-Path (Join-Path $RootDir "mobile\public")) {
    Copy-Item (Join-Path $RootDir "mobile\public") (Join-Path $MobStage "public") -Recurse
}
Copy-Item (Join-Path $RootDir "mobile\dist") (Join-Path $MobStage "dist") -Recurse

# Copy docs
if (Test-Path (Join-Path $RootDir "docs")) {
    Copy-Item (Join-Path $RootDir "docs") (Join-Path $StageDir "docs") -Recurse
}

Compress-Archive -Path $StageDir -DestinationPath $ZipPath -Force
Remove-Item $StageDir -Recurse -Force

Write-Host "Clean public release bundle created: $ZipPath" -ForegroundColor Green
