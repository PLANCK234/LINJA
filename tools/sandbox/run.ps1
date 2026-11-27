# Runs inside Windows Sandbox (a clean Windows): install LINJA as a new user would, start it,
# and leave what happened in C:\linja\out, which is a folder on the host. Started by the
# sandbox's LogonCommand; see sandbox.py next to this file.
param([string]$Scenario = "fresh")

$ErrorActionPreference = "Continue"
$in = "C:\linja\in"
$out = "C:\linja\out"
$log = Join-Path $out "run.log"
$result = [ordered]@{ scenario = $Scenario; started = (Get-Date).ToUniversalTime().ToString("o") }

function Note([string]$m) { "$((Get-Date).ToString('HH:mm:ss')) $m" | Add-Content -Path $log -Encoding utf8 }
function Save { $result | ConvertTo-Json -Depth 4 | Set-Content -Path (Join-Path $out "result.json") -Encoding utf8 }

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
function Shot([string]$name) {
  try {
    $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
    $bmp.Save((Join-Path $out "$name.png"), [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
  } catch { Note "screenshot $name failed: $_" }
}

Note "scenario $Scenario"
$result.windows = "$((Get-CimInstance Win32_OperatingSystem).Caption) $([Environment]::OSVersion.Version)"
$result.webview2 = [bool](Get-ItemProperty "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" -ErrorAction SilentlyContinue)

# Another program on 8765, as on a friend's Mac (2026-11-26).
$holder = $null
if ($Scenario -eq "port-taken") {
  $holder = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 8765)
  $holder.Start()
  Note "holding 127.0.0.1:8765"
}

$setup = Get-ChildItem $in -Filter "*setup*.exe" | Select-Object -First 1
if (-not $setup) { Note "no installer in $in"; $result.error = "no installer"; Save; exit 1 }
$result.installer = $setup.Name

# /S is NSIS's own silent switch. Tauri's documentation does not list it, so this run is what checks it.
$t0 = Get-Date
$p = Start-Process -FilePath $setup.FullName -ArgumentList "/S" -PassThru
$p | Wait-Process -Timeout 300 -ErrorAction SilentlyContinue
$exe = Get-ChildItem $env:LOCALAPPDATA -Recurse -Include "linja-desktop.exe", "LINJA.exe" -ErrorAction SilentlyContinue |
  Where-Object { $_.FullName -notmatch "\\Temp\\" } | Select-Object -First 1
$result.install_seconds = [int]((Get-Date) - $t0).TotalSeconds
$result.silent_install = [bool]$exe
$result.exe = if ($exe) { $exe.FullName } else { $null }
Note "installed: $($result.exe) in $($result.install_seconds) s"
Shot "1-installed"
if (-not $exe) { $result.error = "nothing installed after /S"; Save; exit 1 }

# Started the way a user starts it; how long until the backend answers.
$t1 = Get-Date
Start-Process -FilePath $exe.FullName
$api = Join-Path $env:APPDATA "LINJA\run\api.json"
$result.backend_ready = $false
for ($i = 0; $i -lt 360; $i++) {
  if (Test-Path $api) {
    try {
      $info = Get-Content $api -Raw | ConvertFrom-Json
      $r = Invoke-WebRequest -UseBasicParsing -Uri "$($info.url)/api/todos" -Headers @{ Authorization = "Bearer $($info.token)" } -TimeoutSec 5
      if ($r.StatusCode -eq 200) { $result.backend_ready = $true; $result.backend_url = $info.url; break }
    } catch { }
  }
  Start-Sleep -Milliseconds 500
}
$result.ready_seconds = [int]((Get-Date) - $t1).TotalSeconds
Note "backend ready: $($result.backend_ready) at $($result.backend_url) after $($result.ready_seconds) s"

Start-Sleep -Seconds 8
Shot "2-first-window"
Start-Sleep -Seconds 25
Shot "3-later"

# What a bug report would need; the token stays behind.
$data = Join-Path $env:APPDATA "LINJA"
Copy-Item (Join-Path $data "run\backend.log") (Join-Path $out "backend.log") -ErrorAction SilentlyContinue
$result.processes = @(Get-Process | Where-Object { $_.ProcessName -match "linja|python" } | ForEach-Object { $_.ProcessName })
$result.data_files = @(Get-ChildItem $data -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName.Substring($data.Length + 1) } | Where-Object { $_ -notmatch "^runtime\\" } | Select-Object -First 60)
if ($holder) { $holder.Stop() }
$result.finished = (Get-Date).ToUniversalTime().ToString("o")
Save
Note "done"
