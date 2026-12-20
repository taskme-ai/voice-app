# Create a desktop shortcut that launches the voice app with NO console window.
# Run once:  powershell -ExecutionPolicy Bypass -File create_shortcut.ps1
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath('Desktop')

# Shortcut file name "音声入力.lnk" written via unicode code points so this
# script stays pure-ASCII and is read correctly under any codepage.
$name = ([char]0x97F3 + [char]0x58F0 + [char]0x5165 + [char]0x529B) + '.lnk'
$path = Join-Path $desktop $name

$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($path)
$lnk.TargetPath = (Join-Path $base '.venv\Scripts\pythonw.exe')
$lnk.Arguments = '"' + (Join-Path $base 'voice_app.py') + '"'
$lnk.WorkingDirectory = $base
$lnk.IconLocation = (Join-Path $base 'mic.ico')
$lnk.Description = 'Voice input (hands-free)'
$lnk.Save()
Write-Output ('Created: ' + $path)
