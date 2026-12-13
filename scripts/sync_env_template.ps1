#Requires -Version 7.0
<#
.SYNOPSIS
Append missing one-line dotenv assignments without changing existing values.
.DESCRIPTION
Defaults to .env.example and .env in the repository root. Values are copied as
literal text, never evaluated or printed. Supports -WhatIf and -Confirm.
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [ValidateNotNullOrEmpty()]
    [string] $TemplatePath = (Join-Path (Split-Path -Parent $PSScriptRoot) '.env.example'),
    [ValidateNotNullOrEmpty()]
    [string] $EnvironmentPath = (Join-Path (Split-Path -Parent $PSScriptRoot) '.env')
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Read-DotEnvDocument {
    param([string] $LiteralPath)
    if (-not (Test-Path -LiteralPath $LiteralPath -PathType Leaf)) {
        throw "Required dotenv file does not exist: $LiteralPath"
    }
    # StreamReader detects BOMs; without one, default to UTF-8 with no BOM.
    $reader = [System.IO.StreamReader]::new($LiteralPath, $true)
    try {
        $text = $reader.ReadToEnd()
        $encoding = if ($reader.CurrentEncoding.CodePage -eq 65001) {
            [System.Text.UTF8Encoding]::new($false)
        } else {
            $reader.CurrentEncoding
        }
        return [pscustomobject]@{ Text = $text; Encoding = $encoding }
    }
    finally { $reader.Dispose() }
}

$TemplatePath = [System.IO.Path]::GetFullPath($TemplatePath)
$EnvironmentPath = [System.IO.Path]::GetFullPath($EnvironmentPath)
$comparison = if ($IsWindows) { [System.StringComparison]::OrdinalIgnoreCase } else { [System.StringComparison]::Ordinal }
if ([string]::Equals($TemplatePath, $EnvironmentPath, $comparison)) {
    throw 'The template and environment paths must be different.'
}
$template = Read-DotEnvDocument -LiteralPath $TemplatePath
$environment = Read-DotEnvDocument -LiteralPath $EnvironmentPath
function Get-DotEnvKey {
    param([string] $Line)
    $parts = $Line -split '=', 2
    if ($parts.Count -lt 2) { return $null }
    $key = $parts[0].Trim()
    if ($key -clike 'export *') { $key = $key.Substring(7).Trim() }
    # Rejects comments, dotted names, and other non-identifiers.
    if ($key -cmatch '^[A-Za-z_][A-Za-z0-9_]*$') { return $key }
    return $null
}

$knownKeys = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
foreach ($line in (Get-Content -LiteralPath $EnvironmentPath)) {
    $key = Get-DotEnvKey $line
    if ($key) { [void] $knownKeys.Add($key) }
}
$missingLines = [System.Collections.Generic.List[string]]::new()
$missingKeys = [System.Collections.Generic.List[string]]::new()
foreach ($line in (Get-Content -LiteralPath $TemplatePath)) {
    $key = Get-DotEnvKey $line
    if ($key -and $knownKeys.Add($key)) {
        $missingLines.Add($line)
        $missingKeys.Add($key)
    }
}

$changed = $false
if ($missingLines.Count -gt 0 -and $PSCmdlet.ShouldProcess(
    $EnvironmentPath, "Append $($missingLines.Count) missing environment keys"
)) {
    # First line break in the environment file wins; otherwise use the template's, else LF.
    $newline = [regex]::Match("$($environment.Text)$($template.Text)", '\r\n|\n|\r').Value
    if (-not $newline) { $newline = "`n" }
    $separator = if ($environment.Text -match '[^\r\n]\z') { $newline } else { '' }
    $append = $separator + ($missingLines -join $newline) + $newline
    [System.IO.File]::AppendAllText($EnvironmentPath, $append, $environment.Encoding)
    $changed = $true
}
[pscustomobject]@{
    TemplatePath = $TemplatePath
    EnvironmentPath = $EnvironmentPath
    MissingKeys = [string[]] $missingKeys.ToArray()
    AddedKeyCount = $(if ($changed) { $missingKeys.Count } else { 0 })
    Changed = $changed
}
