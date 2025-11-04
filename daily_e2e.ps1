# filename: daily_e2e.ps1
$ErrorActionPreference = "Stop"

# --- 配置 ---
$Api = "http://127.0.0.1:8000/api"
$userCred = @{ username = "ZhaoYue"; password = "Apply1234!" }
$mgrCred  = @{ username = "root"; password = "Apply1234!" }

function Get-Token($cred) {
  $headers = @{ "Content-Type" = "application/json" }
  $body = ($cred | ConvertTo-Json)
  $tok = Invoke-RestMethod -Method Post -Uri "$Api/token/" -Headers $headers -Body $body
  return $tok.access
}

function Get-AuthHeader($access) {
  return @{ Authorization = "Bearer $access"; "Content-Type" = "application/json" }
}

function Get-Summary($auth) {
  return Invoke-RestMethod -Method Get -Uri "$Api/daily/today/summary" -Headers $auth
}

function Upsert-Plan($auth, $date, $content) {
  try {
    $body = @{ date = $date; content = $content } | ConvertTo-Json
    return Invoke-RestMethod -Method Post -Uri "$Api/daily/plans/" -Headers $auth -Body $body
  } catch {
    if ($_.Exception.Response -and ($_.ErrorDetails.Message -match "finalized")) {
      return $null
    }
    throw
  }
}

function Upsert-Report($auth, $date, $content, $qualified, $score) {
  try {
    $body = @{ date = $date; content = $content; is_qualified = $qualified; score = $score } | ConvertTo-Json
    return Invoke-RestMethod -Method Post -Uri "$Api/daily/reports/" -Headers $auth -Body $body
  } catch {
    if ($_.Exception.Response -and ($_.ErrorDetails.Message -match "finalized")) {
      return $null
    }
    throw
  }
}

function Submit-IfDraft($auth, $kind, $id) {
  if (!$id) { return $null }
  try {
    return Invoke-RestMethod -Method Post -Uri "$Api/daily/$kind/$id/submit/" -Headers $auth
  } catch { return $null }
}

function Approve-IfSubmitted($mgrAuth, $kind, $id) {
  if (!$id) { return $null }
  try {
    return Invoke-RestMethod -Method Post -Uri "$Api/daily/$kind/$id/approve/" -Headers $mgrAuth
  } catch { return $null }
}

# --- 1) 获取 token ---
$userAccess = Get-Token $userCred
$mgrAccess  = Get-Token $mgrCred
$userAuth   = Get-AuthHeader $userAccess
$mgrAuth    = Get-AuthHeader  $mgrAccess
Write-Host "User token OK"
Write-Host "Manager/Admin token OK"
""

# --- 2) 获取 Summary ---
$before = Get-Summary $userAuth
Write-Host "=== Summary (before) ==="
$before | ConvertTo-Json -Depth 6
""

$today = (Get-Date).ToString('yyyy-MM-dd')

# --- 3) 早报 ---
$plan = Upsert-Plan $userAuth $today "Top 3 goals today"

# 安全获取 ID 和状态
$planId = $null
$planStatus = $null
if ($plan) {
  $planId = $plan.id
  $planStatus = $plan.status
} elseif ($before.plan) {
  $planId = $before.plan.id
  $planStatus = $before.plan.status
}

Write-Host "Plan upserted (or reused): id=$planId, status=$planStatus"

if ($planId) {
  if ($planStatus -eq "draft") {
    $p2 = Submit-IfDraft $userAuth "plans" $planId
    if ($p2) { $planStatus = $p2.status }
    Write-Host "Plan submitted: status=$planStatus"
  }
  if ($planStatus -eq "submitted") {
    $p3 = Approve-IfSubmitted $mgrAuth "plans" $planId
    if ($p3) { $planStatus = $p3.status }
    Write-Host "Plan approved: status=$planStatus"
  }
}

""

# --- 4) 晚报 ---
$report = Upsert-Report $userAuth $today "Accomplished A/B/C" $true 90

$reportId = $null
$reportStatus = $null
if ($report) {
  $reportId = $report.id
  $reportStatus = $report.status
} elseif ($before.report) {
  $reportId = $before.report.id
  $reportStatus = $before.report.status
}

Write-Host "Report upserted (or reused): id=$reportId, status=$reportStatus"

if ($reportId) {
  if ($reportStatus -eq "draft") {
    $r2 = Submit-IfDraft $userAuth "reports" $reportId
    if ($r2) { $reportStatus = $r2.status }
    Write-Host "Report submitted: status=$reportStatus"
  }
  if ($reportStatus -eq "submitted") {
    $r3 = Approve-IfSubmitted $mgrAuth "reports" $reportId
    if ($r3) { $reportStatus = $r3.status }
    Write-Host "Report approved: status=$reportStatus"
  }
}

""

# --- 5) 待审核统计 ---
try {
  $pending = Invoke-RestMethod -Method Get -Uri "$Api/daily/pending_review_count/" -Headers $mgrAuth
  Write-Host "Pending review count (manager):" ($pending | ConvertTo-Json -Depth 4)
} catch {
  Write-Warning "pending_review_count not available: $($_.Exception.Message)"
}

""

# --- 6) 后置 Summary ---
$after = Get-Summary $userAuth
Write-Host "=== Summary (after) ==="
$after | ConvertTo-Json -Depth 6

