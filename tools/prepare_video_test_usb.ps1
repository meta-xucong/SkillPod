param(
    [Parameter(Mandatory = $true)][ValidatePattern('^[A-Za-z]:\\$')][string]$Drive,
    [Parameter(Mandatory = $true)][string]$PrivateTestFolder,
    [string]$CodexExecutable,
    [string]$CodexHome
)

$ErrorActionPreference = 'Stop'
if (($CodexExecutable -and !$CodexHome) -or (!$CodexExecutable -and $CodexHome)) {
    throw 'Provide both -CodexExecutable and -CodexHome for the AGENT profile, or omit both for normal Codex.'
}
$KitRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).ProviderPath
$Test = (Resolve-Path $PrivateTestFolder).ProviderPath
$Zip = Join-Path $Test 'video-workflow-full.skillpack'
$Issuer = Join-Path $Test 'issuer.key'
$Public = Join-Path $Test 'issuer.pub'
$Content = Join-Path $Test 'video.key'
$Wrap = Join-Path $Test 'runtime-wrap.key'
if ($Test.StartsWith($Drive, [StringComparison]::OrdinalIgnoreCase) -or
    $KitRoot.StartsWith($Drive, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Keep the source and operator keys on the issuer workstation, off the target USB.'
}
foreach ($file in @($Zip, $Issuer, $Public, $Content, $Wrap)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing operator test input: $file" }
}
$Dest = Join-Path $Drive 'skillpod'
$Exe = Join-Path $Dest 'SkillPod.exe'
if ((Test-Path -LiteralPath $Exe)) { throw 'An existing SkillPod.exe will not be overwritten. Use a separate test disk.' }
if ($CodexExecutable) {
    $CodexExecutable = (Resolve-Path -LiteralPath $CodexExecutable).ProviderPath
    $CodexHome = (Resolve-Path -LiteralPath $CodexHome).ProviderPath
    if (!(Test-Path -LiteralPath $CodexExecutable -PathType Leaf) -or
        !(Test-Path -LiteralPath $CodexHome -PathType Container)) { throw 'Invalid Codex paths.' }
}
$Build = Join-Path ([IO.Path]::GetTempPath()) ('skillpod-video-build-' + [Guid]::NewGuid().ToString('N'))
function Run-Checked([string]$program, [string[]]$argv) {
    & $program @argv
    if ($LASTEXITCODE -ne 0) { throw "$program failed ($LASTEXITCODE)." }
}
Push-Location $KitRoot
try {
    Run-Checked 'py' @('-3.12', '-m', 'venv', (Join-Path $Build 'venv'))
    $Python = Join-Path $Build 'venv\Scripts\python.exe'
    Run-Checked $Python @('-m','pip','install','.','pyinstaller==6.20.0')
    $Output = Join-Path $Build 'dist'
    Run-Checked $Python @('-m','tools.build_commercial','--public-key',$Public,'--wrap-key',$Wrap,'--dist',$Output)
    $Signer = Join-Path $Output 'operator\SkillPodSigner.exe'
    Run-Checked $Signer @('sign-usb','--root',$Drive,'--pack',$Zip,'--content-key',$Content,'--signing-key',$Issuer,'--wrap-key',$Wrap)
    $Runtime = Join-Path $Output 'runtime\SkillPod.exe'
    [IO.File]::Copy($Runtime, $Exe, $false)
    if ($CodexExecutable) {
        $argsForUi = @('ui','--codex',$CodexExecutable,'--codex-home',$CodexHome)
        Run-Checked $Exe $argsForUi
    } else {
        Write-Host "Test setup complete. Open $Exe on the test PC as a normal Windows user."
    }
} finally {
    Pop-Location
    if (Test-Path -LiteralPath $Build -PathType Container) {
        Remove-Item -LiteralPath $Build -Recurse -Force
    }
}
