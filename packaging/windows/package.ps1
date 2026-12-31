param(
    [Parameter(Mandatory=$true)][string]$App,
    [Parameter(Mandatory=$true)][string]$Cli,
    [Parameter(Mandatory=$true)][string]$Output,
    [Parameter(Mandatory=$true)][string]$Version
)
$ErrorActionPreference = 'Stop'
$root = Join-Path ([System.IO.Path]::GetTempPath()) ("podcastificator-msix-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $root | Out-Null
try {
    Copy-Item "$App\*" $root -Recurse
    New-Item -ItemType Directory -Force -Path "$root\cli", "$root\Assets" | Out-Null
    Copy-Item "$Cli\*" "$root\cli" -Recurse -Force
    [xml]$manifest = Get-Content "$PSScriptRoot\AppxManifest.xml" -Raw
    $manifest.Package.Identity.Version = $Version
    $manifest.Save("$root\AppxManifest.xml")
    # Reject a loose/unpackaged PRI or a mismatched map before signing or installing.
    $pri = Join-Path $root 'resources.pri'
    if (!(Test-Path $pri)) { throw 'Missing packaged resources.pri; build with build-native.ps1 -ForMsix' }
    $makepri = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\makepri.exe" | Sort-Object FullName -Descending | Select-Object -First 1
    if (!$makepri) { throw 'Windows SDK MakePri not found' }
    $dump = Join-Path ([System.IO.Path]::GetTempPath()) ("podcastificator-pri-" + [guid]::NewGuid() + ".xml")
    try {
        & $makepri.FullName dump /if $pri /of $dump /o
        if ($LASTEXITCODE) { throw 'Package PRI dump failed' }
        [xml]$index = Get-Content $dump -Raw
        $identity = [string]$manifest.Package.Identity.Name
        $maps = $index.SelectNodes("//*[local-name()='ResourceMap']") | ForEach-Object { $_.GetAttribute('name') }
        if ($identity -notin $maps) { throw "PRI resource map does not match package identity $identity (maps: $($maps -join ', '))" }
        Write-Host "Verified package resource map: $identity"
    } finally { Remove-Item $dump -ErrorAction SilentlyContinue }
    Add-Type -AssemblyName System.Drawing
    [xml]$svg = Get-Content "$PSScriptRoot\..\..\src\podcastificator\app\icon.svg" -Raw
    foreach ($asset in @(@{Name='StoreLogo';Size=50},@{Name='Square150x150Logo';Size=150},@{Name='Square44x44Logo';Size=44})) {
        $image = [System.Drawing.Bitmap]::new($asset.Size,$asset.Size)
        $graphics = [System.Drawing.Graphics]::FromImage($image)
        $graphics.SmoothingMode = 'AntiAlias'
        $graphics.ScaleTransform(($asset.Size/512.0),($asset.Size/512.0))
        foreach ($rect in $svg.svg.rect) {
            [float]$x = $rect.x; [float]$y = $rect.y; [float]$w = $rect.width; [float]$h = $rect.height; [float]$r = ([float]$rect.rx) * 2
            $shape = [System.Drawing.Drawing2D.GraphicsPath]::new()
            $shape.AddArc($x,$y,$r,$r,180,90)
            $shape.AddArc(($x+$w-$r),$y,$r,$r,270,90)
            $shape.AddArc(($x+$w-$r),($y+$h-$r),$r,$r,0,90)
            $shape.AddArc($x,($y+$h-$r),$r,$r,90,90)
            $shape.CloseFigure()
            $brush = [System.Drawing.SolidBrush]::new([System.Drawing.ColorTranslator]::FromHtml($rect.fill))
            $graphics.FillPath($brush,$shape)
            $brush.Dispose(); $shape.Dispose()
        }
        $graphics.Dispose()
        $image.Save("$root\Assets\$($asset.Name).png",[System.Drawing.Imaging.ImageFormat]::Png)
        $image.Dispose()
    }
    $makeappx = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\makeappx.exe" | Sort-Object FullName -Descending | Select-Object -First 1
    if (!$makeappx) { throw 'Windows SDK MakeAppx not found' }
    & $makeappx.FullName pack /d $root /p $Output /o
    if ($LASTEXITCODE) { throw "MakeAppx failed: $LASTEXITCODE" }
} finally { Remove-Item $root -Recurse -Force }
