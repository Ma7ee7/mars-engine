# Recreate the isolated Python environment and fetch the pinned lichess-bot client.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$client = Join-Path $root 'bot\lichess-bot'
$commit = (Get-Content (Join-Path $root 'bot\lichess-bot.commit') -Raw).Trim()
if (-not (Test-Path (Join-Path $client 'lib'))) {
    git clone https://github.com/lichess-bot-devs/lichess-bot.git $client
    if ($LASTEXITCODE -ne 0) { throw 'git clone failed' }
    git -C $client checkout --quiet $commit
    if ($LASTEXITCODE -ne 0) { throw 'git checkout failed' }
}
$venv = Join-Path $root '.venv'
if (-not (Test-Path "$venv\Scripts\python.exe")) {
    py -3 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 or newer is required (python.org)' }
}
& "$venv\Scripts\python.exe" -m pip install --quiet -r (Join-Path $root 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
Write-Host 'Setup complete.'
