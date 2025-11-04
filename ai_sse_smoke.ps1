param(
  [string]$Base = "http://127.0.0.1:8000",
  [string]$Username = "ZhaoYue",
  [string]$Password = "Apply1234!",
  [string]$Prompt = "用一句话概括 Sprint 2 的 DoD",
  [switch]$NewSession
)

Write-Host "Health check..."
$h = Invoke-WebRequest -Uri "$Base/api/healthz" -UseBasicParsing
Write-Output ("Healthz: " + $h.Content)

Write-Host "Getting token..."
$tok = Invoke-RestMethod -Method Post -Uri "$Base/api/token/" -ContentType "application/json" `
  -Body (@{username=$Username; password=$Password} | ConvertTo-Json)
$Token = $tok.access
Write-Host ("TOKEN OK: " + $Token.Length + " chars")

# 取最近会话或新建
$SID = $null
if (-not $NewSession) {
  try {
    $list = Invoke-RestMethod -Headers @{Authorization="Bearer $Token"} -Uri "$Base/api/ai/chat/sessions"
    if ($list.Count -gt 0) { $SID = $list[0].id }
  } catch { }
}
if (-not $SID) {
  $created = Invoke-RestMethod -Method Post -Uri "$Base/api/ai/chat/sessions" `
    -Headers @{Authorization="Bearer $Token"} -ContentType "application/json" `
    -Body (@{title="SSE Smoke"} | ConvertTo-Json)
  $SID = $created.id
}
Write-Host "Use session id: $SID"

$Url = "$Base/api/ai/chat/sessions/$SID/messages?stream=1"
Write-Host "POST (SSE): $Url"

# 写入 UTF-8 无 BOM 的 JSON 临时文件（避免编码陷阱）
$tmpJson = [System.IO.Path]::GetTempFileName() + ".json"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($tmpJson, (@{text=$Prompt} | ConvertTo-Json -Compress), $utf8NoBom)

# 找到真正的 curl.exe（避免别名 iwr）
$curl = (Get-Command curl.exe -ErrorAction SilentlyContinue).Source
if (-not $curl) { throw "curl.exe not found in PATH" }

# 直接调用 curl.exe：逐字打印 SSE（Ctrl+C 可中断）
& $curl `
  "--no-buffer" "--silent" "--show-error" `
  "-H" "Authorization: Bearer $Token" `
  "-H" "Content-Type: application/json; charset=utf-8" `
  "--data-binary" "@$tmpJson" `
  "$Url"

Remove-Item $tmpJson -ErrorAction SilentlyContinue






