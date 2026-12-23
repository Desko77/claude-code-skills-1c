#requires -Version 7.0
[CmdletBinding(DefaultParameterSetName='Scan')]
param(
    [Parameter(ParameterSetName='Scan', Mandatory)][string]$Source,
    [Parameter(ParameterSetName='Scan', Mandatory)][string]$Output,
    [Parameter(ParameterSetName='Scan')][string]$Config,
    [Parameter(ParameterSetName='Scan')][string]$Java,
    [Parameter(ParameterSetName='Scan')][string]$Jar,
    [Parameter(ParameterSetName='Delta', Mandatory, Position=0)][string[]]$Compare,
    [Parameter(ParameterSetName='Delta', Position=1)][string]$After
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$cli = Join-Path $PSScriptRoot 'check_bsl.py'
if ($PSCmdlet.ParameterSetName -eq 'Delta') {
    $nativeArgs = @('--compare') + $Compare
    if ($After) { $nativeArgs += $After }
} else {
    $nativeArgs = @('--source', $Source, '--output', $Output)
    if ($Config) { $nativeArgs += @('--config', $Config) }
    if ($Java) { $nativeArgs += @('--java', $Java) }
    if ($Jar) { $nativeArgs += @('--jar', $Jar) }
}
& python -I $cli @nativeArgs
exit $LASTEXITCODE
