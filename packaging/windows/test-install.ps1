param([Parameter(Mandatory=$true)][string]$First,[Parameter(Mandatory=$true)][string]$Upgrade)
$ErrorActionPreference = 'Stop'
# Verify that the installed WinUI app activates and actually discovers the existing project.
function Test-NativeWindow($package) {
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $title = "Caf$([char]0xe9) $([char]0x2014) epis$([char]0xf3)dio"
    $process = Start-Process -FilePath (Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\podcastificator-native.exe") -PassThru
    $deadline = (Get-Date).AddMinutes(2)
    try {
        do {
            $process.Refresh()
            if ($process.HasExited) { throw "Installed app exited prematurely" }
            if ($process.MainWindowHandle -ne 0) {
                $window = [System.Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
                $condition = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty, $title)
                $row = $window.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $condition)
                if ($row) { return }
            }
            Start-Sleep -Milliseconds 500
        } while ((Get-Date) -lt $deadline)
        throw 'Installed WinUI app did not expose the project library'
    } finally {
        if (!$process.HasExited) {
            $process.CloseMainWindow() | Out-Null
            if (!$process.WaitForExit(10000)) { $process.Kill(); $process.WaitForExit() }
        }
    }
}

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
    $exe = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\podcastificator-cli.exe'
    & dotnet run --project frontends/windows/Smoke -- $exe
    if ($LASTEXITCODE) { throw 'Installed CLI smoke failed' }
    Test-NativeWindow $package
    Add-AppxPackage -Path $Upgrade
    $new = Get-AppxPackage -Name MarcosFarias.Podcastificator
    if (!$new -or $new.Version -le $package.Version) { throw 'MSIX upgrade failed' }
    $exe = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\podcastificator-cli.exe'
    $projects = & $exe project list --json | ConvertFrom-Json
    if ($LASTEXITCODE -or $projects.projects.Count -ne 1 -or $projects.projects[0].title -ne ("Caf$([char]0xe9) $([char]0x2014) epis$([char]0xf3)dio")) { throw 'Existing project missing after upgrade' }
    Test-NativeWindow $new
} finally {
    Get-AppxPackage -Name MarcosFarias.Podcastificator | Remove-AppxPackage
    Remove-Item "Cert:\LocalMachine\TrustedPeople\$($cert.Thumbprint)" -ErrorAction SilentlyContinue
    Remove-Item "Cert:\CurrentUser\My\$($cert.Thumbprint)" -ErrorAction SilentlyContinue
    Remove-Item $cer -ErrorAction SilentlyContinue
}
