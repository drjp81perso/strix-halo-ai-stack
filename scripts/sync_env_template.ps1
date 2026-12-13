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
    $reader = [System.IO.StreamReader]::new(
        $LiteralPath, [System.Text.UTF8Encoding]::new($false, $true), $true
    )
    try {
        $text = $reader.ReadToEnd()
        return [pscustomobject]@{ Text = $text; Encoding = $reader.CurrentEncoding }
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
$keyPattern = [regex]::new(
    '^\s*(?:export\s+)?(?<Key>[A-Za-z_][A-Za-z0-9_]*)\s*=',
    [System.Text.RegularExpressions.RegexOptions]::CultureInvariant
)
$knownKeys = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
foreach ($line in ($environment.Text -split '\r\n|\n|\r')) {
    $match = $keyPattern.Match($line)
    if ($match.Success) { [void] $knownKeys.Add($match.Groups['Key'].Value) }
}
$missingLines = [System.Collections.Generic.List[string]]::new()
$missingKeys = [System.Collections.Generic.List[string]]::new()
foreach ($line in ($template.Text -split '\r\n|\n|\r')) {
    $match = $keyPattern.Match($line)
    if ($match.Success -and $knownKeys.Add($match.Groups['Key'].Value)) {
        $missingLines.Add($line)
        $missingKeys.Add($match.Groups['Key'].Value)
    }
}

$changed = $false
if ($missingLines.Count -gt 0 -and $PSCmdlet.ShouldProcess(
    $EnvironmentPath, "Append $($missingLines.Count) missing environment keys"
)) {
    $newline = if ($environment.Text.Contains("`r`n")) { "`r`n" }
        elseif ($environment.Text.Contains("`n")) { "`n" }
        elseif ($environment.Text.Contains("`r")) { "`r" }
        elseif ($template.Text.Contains("`r`n")) { "`r`n" }
        else { [System.Environment]::NewLine }
    $separator = if ($environment.Text.Length -gt 0 -and $environment.Text -notmatch '[\r\n]$') { $newline } else { '' }
    $append = $separator + [string]::Join($newline, $missingLines) + $newline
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
