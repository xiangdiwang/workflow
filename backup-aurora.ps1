<# ==========================================================
  Aurora 一键备份脚本
  - 备份 MinIO 桶(文件) + 后端 SQLite + 桌面端本机用户数据
  - 需要 Docker Desktop 已运行，且 web/minio 容器在跑
  - 默认 web 容器名：govflow-backend-web-1
========================================================== #>

param(
  [string]$WebContainer = "govflow-backend-web-1",
  [string]$BackupRoot   = "$PWD\AuroraBackup"
)

$ErrorActionPreference = "Stop"

# --- 准备输出目录 ---
$ts  = Get-Date -Format "yyyyMMdd_HHmmss"
$out = Join-Path $BackupRoot $ts
New-Item -ItemType Directory -Force -Path $out | Out-Null
New-Item -ItemType Directory -Force -Path "$out\minio"  | Out-Null
New-Item -ItemType Directory -Force -Path "$out\sqlite" | Out-Null

Write-Host ">>> Inspect backend container: $WebContainer" -ForegroundColor Cyan
$envs = docker inspect --format "{{range .Config.Env}}{{println .}}{{end}}" $WebContainer 2>$null
if (-not $envs) { throw "找不到容器 $WebContainer，请确认名字或 docker 是否运行。" }

# 提取 MinIO 相关
function Get-EnvVal([string]$pattern) {
  ($envs | Select-String -Pattern $pattern | Select-Object -First 1).ToString().Split("=",2)[-1]
}
$Bucket      = (Get-EnvVal "MINIO_BUCKET=")
$AK          = ( (Get-EnvVal "MINIO_ROOT_USER="); (Get-EnvVal "MINIO_ACCESS_KEY=") ) | Where-Object { $_ } | Select-Object -First 1
$SK          = ( (Get-EnvVal "MINIO_ROOT_PASSWORD="); (Get-EnvVal "MINIO_SECRET_KEY=") ) | Where-Object { $_ } | Select-Object -First 1
$EndpointRaw = (Get-EnvVal "MINIO_ENDPOINT=")       # 例如 minio:9000
$Endpoint    = ($EndpointRaw -match '^https?://') ? $EndpointRaw : ("http://{0}" -f $EndpointRaw)

# 找到 web 所在网络名，用同一网络访问 minio:9000
$Network = (docker inspect --format "{{range $k,$v := .NetworkSettings.Networks}}{{println $k}}{{end}}" $WebContainer | Select-Object -First 1)

Write-Host ">>> MinIO: endpoint=$Endpoint  bucket=$Bucket  network=$Network" -ForegroundColor Cyan

# --- 备份 MinIO 桶（镜像到本地目录）---
$minioDir = (Resolve-Path "$out\minio").Path
Write-Host ">>> Backup MinIO bucket to $minioDir" -ForegroundColor Yellow
docker run --rm --network $Network -v "$minioDir:/backup" minio/mc `
  sh -lc "mc alias set local $Endpoint $AK $SK && mc mirror --overwrite --preserve local/$Bucket /backup"

# --- 备份后端 SQLite（自动在容器内寻找 *.sqlite3/db.sqlite3）---
Write-Host ">>> Locate SQLite DB in backend container..." -ForegroundColor Yellow
$dbPath = docker exec $WebContainer sh -lc `
  "for p in /app /code /srv /workspace /; do f=\$(find \$p -maxdepth 3 -type f \( -name '*.sqlite3' -o -name 'db.sqlite3' \) 2>/dev/null | head -n1); if [ -n \"\$f\" ]; then echo \$f; break; fi; done"

if ($dbPath) {
  Write-Host ">>> Copy DB: $dbPath" -ForegroundColor Yellow
  docker cp "$WebContainer`:$dbPath" "$out\sqlite\db.sqlite3"
} else {
  Write-Warning "未在容器中找到 SQLite 文件，跳过数据库备份（如使用了 Postgres/MySQL，请单独备份数据库）"
}

# --- 备份桌面端本机用户数据（可选，有就拷）---
$desktopUserData = Join-Path $env:APPDATA "Aurora"
if (-not (Test-Path $desktopUserData)) {
  $desktopUserData = Join-Path $env:APPDATA "govflow-desktop"
}
if (Test-Path $desktopUserData) {
  Write-Host ">>> Backup desktop userData: $desktopUserData" -ForegroundColor Yellow
  Copy-Item $desktopUserData "$out\desktop-userData" -Recurse -Force
}

# --- 保存一份 backend 环境快照，便于恢复参考 ---
$envs | Out-File -Encoding UTF8 "$out\backend_env.txt"

# --- 打包 ZIP ---
$zip = "$out.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path "$out\*" -DestinationPath $zip -Force

Write-Host ">>> DONE. Backup Zip: $zip" -ForegroundColor Green
