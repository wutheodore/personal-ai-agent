$project = $PSScriptRoot
[System.Net.WebRequest]::DefaultWebProxy = $null
$env:NO_PROXY = 'localhost,127.0.0.1'
$python = Join-Path $project '.venv\Scripts\python.exe'
$listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($listener) { throw "Port 8000 is already in use. If this API is running, use connect_api_local.ps1 instead." }
if (!(Test-Path -LiteralPath $python)) { throw 'Project Python environment not found.' }
$token = (& $python -c 'import secrets; print(secrets.token_hex(32))').Trim()
if ($token -notmatch '^[a-f0-9]{64}$') { throw 'Token generation failed.' }
$env:AGENT_API_TOKEN = $token
$base = 'http://127.0.0.1:8000'
$headers = @{ Authorization = "Bearer $token" }
$apiProcess = Start-Process -FilePath $python -WorkingDirectory $project -ArgumentList '-m uvicorn app.api.server:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers' -PassThru
$ready = $false
for ($attempt = 0; $attempt -lt 40; $attempt++) {
    if ($apiProcess.HasExited) { throw 'API process exited. Check its server window.' }
    try {
        $status = Invoke-RestMethod -Uri "$base/api/status" -Headers $headers -TimeoutSec 2 -ErrorAction Stop
        $ready = $true
        break
    } catch { Start-Sleep -Milliseconds 500 }
}
if (!$ready) { throw 'API did not become ready. Check its server window.' }
$tokenDir = Join-Path $env:LOCALAPPDATA 'PersonalLocalAIAgent'
New-Item -ItemType Directory -Path $tokenDir -Force | Out-Null
$tokenFile = Join-Path $tokenDir 'api-token.dpapi'
ConvertTo-SecureString $token -AsPlainText -Force | ConvertFrom-SecureString | Set-Content -LiteralPath $tokenFile -Encoding ascii
. (Join-Path $project 'connect_api_local.ps1')
Write-Host 'API ready. In another VS Code terminal, dot-source connect_api_local.ps1.'
