param(
    [string]$Server = "ubuntu@registsafack.duckdns.org",
    [int]$Port = 2222,
    [string]$Key = "$env:USERPROFILE\.ssh\oracle.key"
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

# What is deployed is main as it is on GitHub, whatever this folder holds: no pull needed first.
git fetch --quiet origin main
if ($LASTEXITCODE -ne 0) { throw "Could not read main from GitHub." }
$unpushed = git rev-list --count origin/main..HEAD
if ([int]$unpushed -gt 0) { throw "This folder has $unpushed commit(s) not on GitHub: push them first (git push), then deploy again." }

$archive = Join-Path $env:TEMP "ausbildung-bot-release.tar.gz"
git archive --format=tar.gz -o $archive origin/main
Write-Host "Deploying $(git log -1 --format='%h %s' origin/main) to $Server"
scp -P $Port -i $Key $archive "${Server}:/tmp/ausbildung-bot-release.tar.gz"
ssh -p $Port -i $Key $Server "tar -xzOf /tmp/ausbildung-bot-release.tar.gz deploy/install.sh | bash -s /tmp/ausbildung-bot-release.tar.gz"
Remove-Item $archive

# Keep this folder in step with what was deployed, when that is a plain fast-forward.
if ((git branch --show-current) -eq "main") {
    git merge --ff-only --quiet origin/main 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Host "Note: this folder was not updated (local changes); the server has main from GitHub." }
}
