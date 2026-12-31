param([Parameter(Mandatory=$true)][string]$First,[Parameter(Mandatory=$true)][string]$Upgrade)
$ErrorActionPreference = 'Stop'
# Ephemeral test publisher only: no production signing keys in the workflow or artifact.
$cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject 'CN=Podcastificator' -CertStoreLocation Cert:\CurrentUser\My
$cer = Join-Path $env:RUNNER_TEMP 'podcastificator-smoke.cer'
Export-Certificate -Cert $cert -FilePath $cer | Out-Null
Import-Certificate -FilePath $cer -CertStoreLocation Cert:\LocalMachine\TrustedPeople | Out-Null
try {
    $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" | Sort-Object FullName -Descending | Select-Object -First 1
    foreach ($file in @($First,$Upgrade)) {
        & $signtool.FullName sign /fd SHA256 /sha1 $cert.Thumbprint $file
        if ($LASTEXITCODE) { throw 'Test signing failed' }
    }
    Add-AppxPackage -Path $First
    $package = Get-AppxPackage -Name MarcosFarias.Podcastificator
    if (!$package) { throw 'MSIX not installed' }
    $exe = Join-Path $package.InstallLocation 'cli\podcastificator-cli.exe'
    & dotnet run --project frontends/windows/Smoke -- $exe
    if ($LASTEXITCODE) { throw 'Installed CLI smoke failed' }
    Add-AppxPackage -Path $Upgrade
    $new = Get-AppxPackage -Name MarcosFarias.Podcastificator
    if (!$new -or $new.Version -le $package.Version) { throw 'MSIX upgrade failed' }
    $exe = Join-Path $new.InstallLocation 'cli\podcastificator-cli.exe'
    $projects = & $exe project list --json | ConvertFrom-Json
    if ($LASTEXITCODE -or $projects.projects.Count -ne 1 -or $projects.projects[0].title -ne ("Caf$([char]0xe9) $([char]0x2014) epis$([char]0xf3)dio")) { throw 'Existing project missing after upgrade' }
} finally {
    Get-AppxPackage -Name MarcosFarias.Podcastificator | Remove-AppxPackage
    Remove-Item "Cert:\LocalMachine\TrustedPeople\$($cert.Thumbprint)" -ErrorAction SilentlyContinue
    Remove-Item "Cert:\CurrentUser\My\$($cert.Thumbprint)" -ErrorAction SilentlyContinue
    Remove-Item $cer -ErrorAction SilentlyContinue
}
