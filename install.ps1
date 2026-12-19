$ErrorActionPreference = "Stop"

$RepoUrl = "https://github.com/BeliedFought/notify-mcp.git"
$Ref = "refs/heads/main"

foreach ($name in @("git", "python")) {
    if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
        Write-Error "missing required command: $name"
        exit 1
    }
}
if (-not (Get-Command "Invoke-WebRequest" -ErrorAction SilentlyContinue)) {
    Write-Error "missing required command: Invoke-WebRequest"
    exit 1
}
if (-not (Get-Command "Expand-Archive" -ErrorAction SilentlyContinue)) {
    Write-Error "missing required command: Expand-Archive"
    exit 1
}

$remoteLines = & git ls-remote $RepoUrl $Ref
if ($LASTEXITCODE -ne 0) {
    Write-Error "git ls-remote failed"
    exit 1
}
$firstLine = $remoteLines | Select-Object -First 1
if (-not $firstLine) {
    Write-Error "cannot resolve remote ref: $Ref"
    exit 1
}
$Sha = ($firstLine -split "`t")[0].Trim()
if (-not $Sha) {
    Write-Error "cannot resolve remote ref: $Ref"
    exit 1
}

$TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("notify-mcp-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TempDir -Force | Out-Null
try {
    $Archive = Join-Path $TempDir "notify-mcp.zip"
    $Url = "https://github.com/BeliedFought/notify-mcp/archive/$Sha.zip"
    Invoke-WebRequest -Uri $Url -OutFile $Archive -UseBasicParsing
    $Extract = Join-Path $TempDir "src"
    Expand-Archive -Path $Archive -DestinationPath $Extract -Force
    $Root = Get-ChildItem -Path $Extract -Directory | Select-Object -First 1
    if (-not $Root) {
        Write-Error "unexpected archive layout"
        exit 1
    }
    $InstallScript = Join-Path $Root.FullName "scripts\install_local.py"
    if (-not (Test-Path $InstallScript)) {
        Write-Error "unexpected archive layout"
        exit 1
    }
    & python $InstallScript --source $Root.FullName --sha $Sha
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
} finally {
    Remove-Item -Recurse -Force $TempDir -ErrorAction SilentlyContinue
}
