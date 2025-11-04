param(
  [string]$Base = "http://127.0.0.1:8000",
  [string]$Username = "ZhaoYue",
  [string]$Password = "Apply1234!",
  [string]$Prompt  = "请用一句话概括 Sprint 2 的 DoD",
  [switch]$NewSession,
  [switch]$Stream   # 加 -Stream 走 SSE；默认非流式
)

$ErrorActionPreference = "Stop"
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}

function Get-JsonUtf8 {
  param([Parameter(Mandatory=$true)][string]$Url,
        [hashtable]$Headers = @{},
        [string]$Method = "GET",
        [string]$Body = $null)

  $tmp = [System.IO.Path]::GetTempFileName()
  try {
    if ($Method -eq "GET") {
      Invoke-WebRequest -UseBasicParsing -Uri $Url -Headers $Headers -OutFile $tmp | Out-Null
    } else {
      Invoke-WebRequest -UseBasicParsing -Method $Method -Uri $Url -Headers $Headers `
        -ContentType "application/json; charset=utf-8" -Body $Body -OutFile $tmp | Out-Null
    }
    $raw = Get-Content -LiteralPath $tmp -Raw -Encoding UTF8
    return $raw | ConvertFrom-Json
  } finally {
    Remove-Item -LiteralPath $tmp -ErrorAction SilentlyContinue
  }
}

Write-Host "Health check..."
$hz = Get-JsonUtf8 -Url "$Base/api/healthz"
Write-Host ("Healthz: " + ($hz | ConvertTo-Json -Compress))

Write-Host "Getting token..."
$tokResp = Get-JsonUtf8 -Url "$Base/api/token/" -Method POST -Body (@{
  username = $Username
  password = $Password
} | ConvertTo-Json -Compress)
$Token = $tokResp.access
if (-not $Token) { throw "No access token." }
Write-Host ("TOKEN OK: {0} chars" -f $Token.Length)

# 选会话或新建
if ($NewSession) {
  Write-Host "Creating new session..."
  $sess = Get-JsonUtf8 -Url "$Base/api/ai/chat/sessions" -Method POST -Headers @{ Authorization = "Bearer $Token" } `
    -Body (@{ title = "PS Ask $(Get-Date -Format 's')" } | ConvertTo-Json -Compress)
  $SID = $sess.id
} else {
  $list = Get-JsonUtf8 -Url "$Base/api/ai/chat/sessions" -Headers @{ Authorization = "Bearer $Token" }
  $SID = if ($list -and $list.Count -gt 0) { $list[0].id } else { $null }
  if (-not $SID) {
    Write-Host "No session yet. Creating one..."
    $sess = Get-JsonUtf8 -Url "$Base/api/ai/chat/sessions" -Method POST -Headers @{ Authorization = "Bearer $Token" } `
      -Body (@{ title = "PS Ask $(Get-Date -Format 's')" } | ConvertTo-Json -Compress)
    $SID = $sess.id
  }
}
Write-Host "Use session id: $SID"

# 非流式：直接拿答案
function Post-NonStream {
  param([string]$Content)
  Write-Host "POST (non-stream)..."
  $resp = Get-JsonUtf8 -Url "$Base/api/ai/chat/sessions/$SID/messages" `
    -Method POST -Headers @{ Authorization = "Bearer $Token" } `
    -Body (@{ content = $Content } | ConvertTo-Json -Compress)

  $assistant = $resp.assistant
  $ans = if ($assistant -and $assistant.content) { $assistant.content } elseif ($assistant -and $assistant.text) { $assistant.text } else { "" }

  Write-Host "`n=== ANSWER (non-stream) ==="
  Write-Host $ans

  Show-LastTwo
}

# 流式（SSE）：用 curl.exe -N
function Post-Stream {
  param([string]$Content)
  $uri  = "$Base/api/ai/chat/sessions/$SID/messages?stream=1"
  Write-Host "POST (SSE): $uri"

  $json = (@{ content = $Content } | ConvertTo-Json -Compress)

  $accum = New-Object System.Text.StringBuilder
  $args = @(
    '--silent',         # 关闭进度条（不往 stderr 打）
    '--show-error',     # 真出错时仍显示错误
    '--no-buffer',      # 等价于 -N，逐行刷出
    '--http1.1',        # 明确 HTTP/1.1，SSE 更稳
    '-X','POST',
    '-H', ("Authorization: Bearer {0}" -f $Token),
    '-H', 'Accept: */*',                               # 避免 406
    '-H', 'Content-Type: application/json; charset=utf-8',
    '--data', $json,
    $uri
  )

  # 不要 2>&1 —— 避免把 stderr 当作错误对象注入管道
  & curl.exe @args | ForEach-Object {
    $line = $_.ToString()
    if ($line -match '^\s*data:\s*(\{.*\})\s*$') {
      try {
        $o = $matches[1] | ConvertFrom-Json
        $d = $o.delta
        if ($d) { [void]$accum.Append($d); Write-Host -NoNewline $d }
      } catch {}
    }
  }

  # 如果 curl 非 0，给个提示（不会打断已输出的内容）
  if ($LASTEXITCODE -ne 0) {
    Write-Warning "curl exited with code $LASTEXITCODE"
  }

  Write-Host "`n`n=== ANSWER (stream) ==="
  Write-Host $accum.ToString()

  Show-LastTwo
}

function Show-LastTwo {
  # 读取历史时强制按 UTF-8 解码，避免中文乱码
  $detail = Get-JsonUtf8 -Url "$Base/api/ai/chat/sessions/$SID" -Headers @{ Authorization = "Bearer $Token" }
  $last = $detail.messages | Select-Object -Last 2
  Write-Host "`n=== Last 2 messages (persisted) ==="
  foreach ($m in $last) {
    $content = if ($m.content) { $m.content } else { $m.text }
    "{0} [{1}]: {2}" -f $m.id, $m.role, $content
  }
}

if ($Stream) {
  Post-Stream -Content $Prompt
} else {
  Post-NonStream -Content $Prompt
}



