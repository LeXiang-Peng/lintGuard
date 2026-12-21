# 使用本机已安装的 PyInstaller 构建单文件 lintGuard.exe
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Src = Join-Path $Root "lintguard.py"
$Dist = Join-Path $Root "dist"
$Work = Join-Path $Root "build"
$Spec = Join-Path $Root "build"

New-Item -ItemType Directory -Force -Path $Dist | Out-Null
python -m PyInstaller --noconfirm --clean --onefile --console --name lintGuard --distpath $Dist --workpath $Work --specpath $Spec $Src
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$Exe = Join-Path $Dist "lintGuard.exe"
if (-not (Test-Path $Exe)) { throw "构建失败：未找到 $Exe" }

$WorkspaceExe = Join-Path (Split-Path -Parent $Root) "lintGuard.exe"
Copy-Item -Force $Exe $WorkspaceExe
Write-Host "Built: $Exe"
Write-Host "Copied: $WorkspaceExe"
