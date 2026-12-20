# 音声入力アプリを完全に終了する（右上のバーが見つからないときの最終手段）。
# 通常は stop.bat をダブルクリックして使う。
$found = @(Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like '*python*' -and $_.CommandLine -like '*voice_app.py*'
})
if ($found.Count -eq 0) {
    Write-Host '音声入力は起動していません。'
} else {
    $found | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host ('音声入力を終了しました（プロセス ' + $found.Count + ' 個）。')
}
