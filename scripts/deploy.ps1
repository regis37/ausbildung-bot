param(
    [string]$Server = "ubuntu@registsafack.duckdns.org",
    [int]$Port = 2222,
    [string]$Key = "$env:USERPROFILE\.ssh\oracle.key"
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$changes = git status --porcelain --untracked-files=no
if ($changes) { throw "Commit your changes first: only committed code is deployed." }

$archive = Join-Path $env:TEMP "ausbildung-bot-release.tar.gz"
git archive --format=tar.gz -o $archive HEAD
Write-Host "Deploying $(git rev-parse --short HEAD) to $Server"
scp -P $Port -i $Key $archive "${Server}:/tmp/ausbildung-bot-release.tar.gz"
ssh -p $Port -i $Key $Server "tar -xzOf /tmp/ausbildung-bot-release.tar.gz deploy/install.sh | bash -s /tmp/ausbildung-bot-release.tar.gz"
Remove-Item $archive
