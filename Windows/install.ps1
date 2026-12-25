param(
    [string]$Executable = (Join-Path $PSScriptRoot "dist\Notype-Windows.exe"),
    [switch]$DesktopShortcut
)

$ErrorActionPreference = "Stop"
$source = (Resolve-Path -LiteralPath $Executable).Path
$installDirectory = Join-Path $env:LOCALAPPDATA "Programs\Notype"
New-Item -ItemType Directory -Force -Path $installDirectory | Out-Null
$target = Join-Path $installDirectory "Notype.exe"
if ($source -ne $target) {
    # Windows can hold on to the old file for some seconds after Notype was closed.
    for ($try = 1; ; $try++) {
        try { Copy-Item -LiteralPath $source -Destination $target -Force; break }
        catch [System.IO.IOException] { if ($try -ge 15) { throw }; Start-Sleep 1 }
    }
}

$shell = New-Object -ComObject WScript.Shell
function New-NotypeShortcut([string]$Folder) {
    $link = $shell.CreateShortcut((Join-Path $Folder "Notype.lnk"))
    $link.TargetPath = $target
    $link.WorkingDirectory = $installDirectory
    $link.Description = "Notype voice dictation and typewriter"
    $link.Save()
}

New-NotypeShortcut ([Environment]::GetFolderPath("Programs"))
if ($DesktopShortcut) { New-NotypeShortcut ([Environment]::GetFolderPath("Desktop")) }
Write-Host "Notype installed for the current Windows user."
