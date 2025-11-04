# approve-demo.ps1 (v2) — Windows PowerShell 5.1 兼容

$BASE = "http://127.0.0.1:8000"
$APPLICANT_ID = 1
$ADMIN_USER = "ZhaoYue"
$ADMIN_PASS = "Apply1234!"
$DEPT_USER  = "dept1"
$DEPT_PASS  = "dept123456"
$FIN_USER   = "fin1"
$FIN_PASS   = "fin123456"

function New-BasicHeader($user,$pass){
  $pair = "{0}:{1}" -f $user,$pass
  $b64  = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($pair))
  return @{ Authorization = "Basic $b64"; "Content-Type"="application/json" }
}

function Post-Json($url,$obj,$user,$pass){
  $hdr = New-BasicHeader $user $pass
  $json = ($obj | ConvertTo-Json -Depth 10)
  try { Invoke-RestMethod -Method Post -Uri $url -Headers $hdr -Body $json }
  catch { Write-Host "POST $url FAILED"; throw }
}

function Get-Json($url,$user,$pass){
  $hdr = New-BasicHeader $user $pass
  try { Invoke-RestMethod -Method Get -Uri $url -Headers $hdr }
  catch { Write-Host "GET $url FAILED"; throw }
}

Write-Host "== Create request (admin) =="
$create = Post-Json "$BASE/api/requests/" @{
  title     = "Travel Reimbursement"
  applicant = $APPLICANT_ID
  payload   = @{ amount = 1500; reason = "conference" }
  due_at    = "2025-09-01T12:00:00Z"
} $ADMIN_USER $ADMIN_PASS
$REQ_ID = $create.id
Write-Host "Created: id=$REQ_ID, status=$($create.status)"

Write-Host "== draft -> dept_approve (dept1) =="
$step1 = Post-Json "$BASE/api/requests/$REQ_ID/transition/" @{ to = "dept_approve" } $DEPT_USER $DEPT_PASS
Write-Host "status=$($step1.status)"

Write-Host "== dept_approve -> finance_approve (fin1) =="
$step2 = Post-Json "$BASE/api/requests/$REQ_ID/transition/" @{ to = "finance_approve" } $FIN_USER $FIN_PASS
Write-Host "status=$($step2.status)"

Write-Host "== finance_approve -> approved (fin1) =="
$step3 = Post-Json "$BASE/api/requests/$REQ_ID/transition/" @{ to = "approved" } $FIN_USER $FIN_PASS
Write-Host "status=$($step3.status)"

Write-Host "== Final check (admin) =="
$final = Get-Json "$BASE/api/requests/$REQ_ID/" $ADMIN_USER $ADMIN_PASS
Write-Host "FINAL status=$($final.status)"

