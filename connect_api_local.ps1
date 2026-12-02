$base = 'http://127.0.0.1:8000'
[System.Net.WebRequest]::DefaultWebProxy = $null
$env:NO_PROXY = 'localhost,127.0.0.1'
$token = $null
$headers = @{}
$tokenFile = Join-Path $env:LOCALAPPDATA 'PersonalLocalAIAgent\api-token.dpapi'
if (!(Test-Path -LiteralPath $tokenFile)) { throw 'Start the API with start_api_local.ps1 first.' }
$secureToken = (Get-Content -LiteralPath $tokenFile -Raw -ErrorAction Stop).Trim() | ConvertTo-SecureString -ErrorAction Stop
$token = ([System.Net.NetworkCredential]::new('', $secureToken)).Password
if ($token -notmatch '^[a-f0-9]{64}$') { $token = $null; throw 'Stored API token is invalid.' }
$headers = @{ Authorization = "Bearer $token" }
function Get-Api { param([string]$Path) Invoke-RestMethod -Uri "$base$Path" -Headers $headers -TimeoutSec 240 -ErrorAction Stop }
function Send-Api { param([string]$Path,[hashtable]$Body) Invoke-RestMethod -Uri "$base$Path" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body ($Body | ConvertTo-Json -Depth 8) -TimeoutSec 240 -ErrorAction Stop }
try {
    $status = Get-Api '/api/status'
    if (!$status.version -or !$status.model) { throw 'Invalid API status response.' }
    Write-Host "Connected to API V$($status.version) using $($status.model)." -ForegroundColor Green
} catch {
    $token = $null
    $headers = @{}
    throw "API connection failed: $($_.Exception.Message)"
}
