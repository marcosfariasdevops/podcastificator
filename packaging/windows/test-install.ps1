param([Parameter(Mandatory=$true)][string]$First,[Parameter(Mandatory=$true)][string]$Upgrade,[string]$Portable)
$ErrorActionPreference = 'Stop'
# Verify that the installed WinUI app activates and actually discovers the existing project.
function Test-NativeWindow($package, [string]$portablePath) {
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $title = "Caf$([char]0xe9) $([char]0x2014) epis$([char]0xf3)dio"
    $started = Get-Date
    $expectedPath = if ($portablePath) { Join-Path $portablePath 'Podcastificator.exe' } else { Join-Path $package.InstallLocation 'Podcastificator.exe' }
    $trace = Join-Path $env:RUNNER_TEMP ("podcastificator-startup-" + [guid]::NewGuid() + ".log")
    $env:PODCASTIFICATOR_STARTUP_LOG = $trace
    $launch = if ($portablePath) { $expectedPath } else { Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\podcastificator-native.exe" }
    $launcher = Start-Process -FilePath $launch -PassThru
    $deadline = $started.AddMinutes(2)
    $process = $null
    try {
        do {
            # App execution aliases can return an activation process rather than the real WinUI process.
            # Resolve the exact installed executable and require its actual UI Automation tree.
            $process = Get-Process -Name Podcastificator -ErrorAction SilentlyContinue |
                Where-Object { $_.Path -eq $expectedPath -and $_.StartTime -ge $started.AddSeconds(-1) } |
                Select-Object -First 1
            if ($process) {
                $process.Refresh()
                if (!$process.HasExited -and $process.MainWindowHandle -ne 0) {
                    $window = [System.Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
                    $condition = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty, $title)
                    $row = $window.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $condition)
                    if ($row) { Write-Host "Installed WinUI library verified (PID $($process.Id))"; return }
                }
            }
            Start-Sleep -Milliseconds 500
        } while ((Get-Date) -lt $deadline)
        $launcher.Refresh()
        if ($launcher.HasExited) { Write-Host "Alias launch PID $($launcher.Id) exited with code $($launcher.ExitCode)" }
        foreach ($log in @('Application','Microsoft-Windows-AppModel-Runtime/Admin')) {
            Get-WinEvent -FilterHashtable @{LogName=$log; StartTime=$started} -ErrorAction SilentlyContinue |
                Where-Object { $_.Message -match 'Podcastificator' } |
                Select-Object -First 10 TimeCreated,Id,ProviderName,Message | Format-List | Out-Host
        }
        throw 'Installed WinUI app did not expose the project library'
    } finally {
        if (Test-Path $trace) { Write-Host 'WinUI startup trace:'; Get-Content $trace | Out-Host; Remove-Item $trace }
        Remove-Item Env:PODCASTIFICATOR_STARTUP_LOG -ErrorAction SilentlyContinue
        # Clean up only the exact package executable launched by this test.
        Get-Process -Name Podcastificator -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -eq $expectedPath -and $_.StartTime -ge $started.AddSeconds(-1) } |
            ForEach-Object {
                if (!$_.HasExited) {
                    $_.CloseMainWindow() | Out-Null
                    if (!$_.WaitForExit(10000)) { $_.Kill(); $_.WaitForExit() }
                }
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

# Verify the exact extracted ZIP without MSIX registration or runner certificate.
if ($Portable) {
    $exe = Join-Path $Portable 'cli\podcastificator-cli.exe'
    $projects = & $exe project list --json | ConvertFrom-Json
    if ($LASTEXITCODE -or $projects.projects.Count -ne 1 -or $projects.projects[0].title -ne ("Caf$([char]0xe9) $([char]0x2014) epis$([char]0xf3)dio")) { throw 'Existing project missing in portable ZIP' }
    Test-NativeWindow $null $Portable
}
