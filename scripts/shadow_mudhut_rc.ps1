# Operator-run wrapper: copies a supplied, extracted bundle, then starts only its shadow stage.
# No command is executed inside the live Mudhut container. No account or image is published.
param(
  [Parameter(Mandatory=$true)][string]$BundleDirectory,
  [Parameter(Mandatory=$true)][string]$State,
  [string]$Core = 'root@docker-host',
  [string]$Directory = '/opt/stacks/mudhut',
  [string]$App = 'mudhut',
  [string[]]$AllowOrigin = @(),
  [int]$AdminPort = 8198,
  [int]$PlayerPort = 8199
)
$ErrorActionPreference = 'Stop'
foreach ($value in @($State,$Directory)) {
  if ($value -notmatch '^/[A-Za-z0-9_./-]+$' -or $value.Contains('..')) { throw 'Use explicit absolute POSIX paths without parent traversal.' }
}
if ($Core -notmatch '^[A-Za-z0-9_.@:-]+$' -or $App -notmatch '^[A-Za-z0-9_.-]+$') { throw 'Invalid SSH target or app name.' }
if ($AdminPort -lt 1 -or $AdminPort -gt 65535 -or $PlayerPort -lt 1 -or $PlayerPort -gt 65535 -or $AdminPort -eq $PlayerPort) { throw 'Invalid shadow ports.' }
$bundlePath = (Resolve-Path -LiteralPath $BundleDirectory).Path
if (-not (Test-Path -LiteralPath (Join-Path $bundlePath 'release.json') -PathType Leaf)) { throw 'Supply the extracted release folder containing release.json.' }
foreach ($origin in $AllowOrigin) {
  if ($origin -notmatch '^https?://[A-Za-z0-9_.:\[\]-]+$') { throw 'AllowOrigin entries must be explicit origins with no credentials, paths or shell syntax.' }
}
$remoteTemp = (& ssh -o BatchMode=yes -o StrictHostKeyChecking=yes $Core 'mktemp -d /tmp/mudhut-cutover.XXXXXXXX').Trim()
if ($LASTEXITCODE -or $remoteTemp -notmatch '^/tmp/mudhut-cutover\.[A-Za-z0-9]+$') { throw 'Cannot create unique remote bundle folder.' }
& scp -o BatchMode=yes -o StrictHostKeyChecking=yes -r -- $bundlePath "${Core}:$remoteTemp/bundle"
if ($LASTEXITCODE) { throw 'Bundle copy failed.' }
$originArgs = ($AllowOrigin | ForEach-Object { " --allow-origin '$_'" }) -join ''
$command = "python3 '$remoteTemp/bundle/scripts/live_cutover.py' shadow --bundle '$remoteTemp/bundle' --directory '$Directory' --state '$State' --app '$App' --admin-port $AdminPort --player-port $PlayerPort$originArgs"
& ssh -o BatchMode=yes -o StrictHostKeyChecking=yes $Core $command
if ($LASTEXITCODE) { throw 'Shadow stage failed. The wrapper did not request a live cutover.' }
Write-Host "Shadow ready on core loopback ports $AdminPort/$PlayerPort. Use an SSH tunnel and review game-comparison.json."
Write-Host "Keep the bundle at $remoteTemp/bundle. The cutover and rollback commands are in docs/live-cutover.md."
