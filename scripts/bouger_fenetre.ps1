param([string]$app, [string]$disp)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class Win5 {
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool MoveWindow(IntPtr hWnd, int X, int Y, int nWidth, int nHeight, bool bRepaint);
}
"@
if ($app -ne "") {
    $p = Get-Process | Where-Object { $_.MainWindowTitle -like "*$app*" -and $_.MainWindowHandle -ne 0 } | Select-Object -First 1
    if ($p) { $hwnd = $p.MainWindowHandle } else { $hwnd = [Win5]::GetForegroundWindow() }
} else {
    $hwnd = [Win5]::GetForegroundWindow()
}
$target = [System.Windows.Forms.Screen]::AllScreens | Where-Object { $_.DeviceName -like "*$disp*" } | Select-Object -First 1
if (-not $target) { $target = [System.Windows.Forms.Screen]::PrimaryScreen }
[Win5]::ShowWindow($hwnd, 9)
[Win5]::MoveWindow($hwnd, $target.WorkingArea.X, $target.WorkingArea.Y, $target.WorkingArea.Width, $target.WorkingArea.Height, $true)
[Win5]::ShowWindow($hwnd, 3)
