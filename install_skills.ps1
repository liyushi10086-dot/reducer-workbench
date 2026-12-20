param(
    [string]$TargetDir = (Join-Path $HOME ".codex\skills")
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$SourceSkills = Join-Path $RepoRoot "skills"

if (-not (Test-Path $TargetDir)) {
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
}

foreach ($name in @("mechanical-design", "mechanical-design-auditor", "mechanical-drafting-expert")) {
    $src = Join-Path $SourceSkills $name
    $dst = Join-Path $TargetDir $name
    if (Test-Path $dst) {
        Remove-Item -Path $dst -Recurse -Force
    }
    Copy-Item -Path $src -Destination $dst -Recurse -Force
    Write-Host "Installed skill: $name -> $dst"
}
Write-Host "Done. All 3 v1.1 skills are installed in $TargetDir"
