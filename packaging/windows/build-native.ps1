param([Parameter(Mandatory=$true)][string]$Output)
$ErrorActionPreference = 'Stop'
$destination = [System.IO.Path]::GetFullPath($Output)
$vswhere = Join-Path "${env:ProgramFiles(x86)}" 'Microsoft Visual Studio\Installer\vswhere.exe'
$msbuild = & $vswhere -latest -products '*' -requires Microsoft.Component.MSBuild -find 'MSBuild\Current\Bin\MSBuild.exe' | Select-Object -First 1
if (!$msbuild) { throw 'Visual Studio MSBuild not found; install the Windows application development workload' }
Push-Location "$PSScriptRoot\..\..\frontends\windows"
try {
    & $msbuild App/Podcastificator.csproj /restore /t:Publish /p:Configuration=Release /p:Platform=x64 "/p:PublishDir=$destination\"
    if ($LASTEXITCODE) { throw "Native build failed: $LASTEXITCODE" }
    if (!(Test-Path "$destination\Podcastificator.exe")) { throw 'Missing published WinUI executable' }
    # Unpackaged MRTCore builds may generate the application's PRI without copying it to PublishDir.
    if (!(Test-Path "$destination\Podcastificator.pri")) {
        $pri = Get-ChildItem App/bin -Recurse -Filter Podcastificator.pri | Where-Object FullName -NotMatch '\\publish\\' | Select-Object -First 1
        if ($pri) { Copy-Item $pri.FullName $destination }
    }
} finally { Pop-Location }
