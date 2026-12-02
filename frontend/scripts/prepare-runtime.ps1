$ErrorActionPreference = 'Stop'
$frontendRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$projectRoot = (Resolve-Path (Join-Path $frontendRoot '..')).Path
$venvRoot = Join-Path $projectRoot '.venv'
$venvConfig = Join-Path $venvRoot 'pyvenv.cfg'
$sitePackages = Join-Path $venvRoot 'Lib\site-packages'
if (-not (Test-Path -LiteralPath $venvConfig) -or -not (Test-Path -LiteralPath $sitePackages)) { throw 'The project Python environment is missing.' }
$homeLine = Get-Content -LiteralPath $venvConfig | Where-Object { $_ -match '^home\s*=' } | Select-Object -First 1
if (-not $homeLine) { throw 'The base Python location was not found in pyvenv.cfg.' }
$pythonHome = ($homeLine -replace '^home\s*=\s*', '').Trim()
$pythonHome = (Resolve-Path -LiteralPath $pythonHome).Path
$stagingRoot = [IO.Path]::GetFullPath((Join-Path $frontendRoot 'release-staging'))
$pythonTarget = [IO.Path]::GetFullPath((Join-Path $stagingRoot 'python'))
$expectedTarget = [IO.Path]::GetFullPath((Join-Path $frontendRoot 'release-staging\python'))
if ($pythonTarget -ne $expectedTarget -or -not $pythonTarget.StartsWith($frontendRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw 'Refusing to write outside the frontend staging folder.' }
if (Test-Path -LiteralPath $pythonTarget) { Remove-Item -LiteralPath $pythonTarget -Recurse -Force }
New-Item -ItemType Directory -Path $pythonTarget -Force | Out-Null
$requiredFiles = @('python.exe', 'python3.dll', 'python312.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'LICENSE.txt')
foreach ($name in $requiredFiles) {
  $source = Join-Path $pythonHome $name
  if (-not (Test-Path -LiteralPath $source)) { throw "Required Python runtime file is missing: $name" }
  Copy-Item -LiteralPath $source -Destination $pythonTarget
}
$zipStdlib = Join-Path $pythonHome 'python312.zip'
if (Test-Path -LiteralPath $zipStdlib) { Copy-Item -LiteralPath $zipStdlib -Destination $pythonTarget }
$sourceDlls = Join-Path $pythonHome 'DLLs'
if (-not (Test-Path -LiteralPath $sourceDlls)) { throw 'Python DLLs folder is missing.' }
Copy-Item -LiteralPath $sourceDlls -Destination $pythonTarget -Recurse
$sourceLib = Join-Path $pythonHome 'Lib'
$targetLib = Join-Path $pythonTarget 'Lib'
New-Item -ItemType Directory -Path $targetLib -Force | Out-Null
$sourceLibPrefix = $sourceLib.TrimEnd('\') + '\'
Get-ChildItem -LiteralPath $sourceLib -Recurse -File -Force | Where-Object {
  $relative = $_.FullName.Substring($sourceLibPrefix.Length)
  $relative -notmatch '^(site-packages|test)\\' -and $relative -notmatch '\\__pycache__\\' -and $_.Extension -ne '.pyc'
} | ForEach-Object {
  $relative = $_.FullName.Substring($sourceLibPrefix.Length)
  $destination = Join-Path $targetLib $relative
  $destinationDir = Split-Path -Parent $destination
  New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null
  Copy-Item -LiteralPath $_.FullName -Destination $destination
}
$targetSitePackages = Join-Path $targetLib 'site-packages'
New-Item -ItemType Directory -Path $targetSitePackages -Force | Out-Null
Get-ChildItem -LiteralPath $sitePackages -Force | ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $targetSitePackages -Recurse -Force }
$env:PYTHONPATH = $projectRoot
$env:PYTHONNOUSERSITE = '1'
Push-Location $projectRoot
try {
  & (Join-Path $pythonTarget 'python.exe') -c "import fastapi, uvicorn, pydantic; import app.api.server; print('Portable backend runtime ready')"
  if ($LASTEXITCODE -ne 0) { throw 'Portable Python runtime could not import the backend.' }
} finally { Pop-Location }
Write-Host 'Bundled Python runtime staged without the global site-packages folder.'
