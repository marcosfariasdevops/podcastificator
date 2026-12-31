param([Parameter(Mandatory=$true)][string]$Output,[switch]$ForMsix)
$ErrorActionPreference = 'Stop'
$destination = [System.IO.Path]::GetFullPath($Output)
$vswhere = Join-Path "${env:ProgramFiles(x86)}" 'Microsoft Visual Studio\Installer\vswhere.exe'
$msbuild = & $vswhere -latest -products '*' -requires Microsoft.Component.MSBuild -find 'MSBuild\Current\Bin\MSBuild.exe' | Select-Object -First 1
if (!$msbuild) { throw 'Visual Studio MSBuild not found; install the Windows application development workload' }
Push-Location "$PSScriptRoot\..\..\frontends\windows"
try {
    $priName = 'Podcastificator.pri'
    $priArgs = @()
    if ($ForMsix) {
        # Package identity changes MRT resource discovery; build the actual package index, not a renamed loose PRI.
        [xml]$manifest = Get-Content "$PSScriptRoot\AppxManifest.xml" -Raw
        $priName = 'resources.pri'
        $priArgs = @("/p:ProjectPriFileName=$priName", "/p:ProjectPriIndexName=$($manifest.Package.Identity.Name)")
    }
    & $msbuild App/Podcastificator.csproj /restore /t:Publish /p:Configuration=Release /p:Platform=x64 "/p:PublishDir=$destination\" @priArgs
    if ($LASTEXITCODE) { throw "Native build failed: $LASTEXITCODE" }
    if (!(Test-Path "$destination\Podcastificator.exe")) { throw 'Missing published WinUI executable' }
    # Publish can omit the PRI and compiled XAML generated in the build output.
    $bin = 'App\bin\x64\Release\net8.0-windows10.0.19041.0\win-x64'
    foreach ($name in @($priName,'App.xbf','MainWindow.xbf')) {
        $source = Join-Path $bin $name
        if (!(Test-Path $source)) { throw "Missing generated WinUI resource: $source" }
        Copy-Item $source (Join-Path $destination $name) -Force
    }
} finally { Pop-Location }
