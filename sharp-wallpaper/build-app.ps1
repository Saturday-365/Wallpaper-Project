$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$source = Join-Path $PSScriptRoot 'WallpaperGenerator.cs'
$binary = Join-Path $PSScriptRoot 'WallpaperGenerator.exe'
& $compiler /nologo /target:winexe /optimize+ /codepage:65001 /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/out:$binary" $source (Join-Path $PSScriptRoot 'ModelPage.cs') (Join-Path $PSScriptRoot 'CropDialog.cs')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output $binary
