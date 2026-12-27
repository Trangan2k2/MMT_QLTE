# Quản lý vòng đời Windows Service 'OGKService' cho OpenGuard Kids
# Hỗ trợ: install, start, stop, restart, uninstall, status
param(
    [ValidateSet('install', 'start', 'stop', 'restart', 'uninstall', 'status')]
    [string]$Action = 'status',
    [string]$PythonExe = "python.exe",
    [string]$AgentDir = "",
    [string]$DnsAddress = "127.0.0.1",
    [string]$BackupPath = "$env:ProgramData\OpenGuardKids\dns_backup.json"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ServiceName = "OGKService"
$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
if ([string]::IsNullOrWhiteSpace($AgentDir)) {
    $AgentDir = Split-Path -Parent $ScriptDir
}
$DnsScript = Join-Path $ScriptDir "windows_dns.ps1"

function Test-IsAdministrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Assert-Administrator {
    if (-not (Test-IsAdministrator)) {
        throw "Thao tác '$Action' yêu cầu quyền Administrator."
    }
}

function Invoke-DnsScript {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet('restore', 'status')]
        [string]$DnsAction
    )
    if (-not (Test-Path -LiteralPath $DnsScript)) {
        Write-Warning "[OGK-SVC] Không tìm thấy script DNS: $DnsScript"
        return
    }
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $DnsScript -Action $DnsAction -DnsAddress $DnsAddress -BackupPath $BackupPath
}

function Install-OgkService {
    Assert-Administrator
    Push-Location -LiteralPath $AgentDir
    try {
        & $PythonExe agent\win_service.py --startup auto install
        if ($LASTEXITCODE -ne 0) {
            throw "Không thể đăng ký service $ServiceName bằng '$PythonExe agent\win_service.py --startup auto install' (mã thoát $LASTEXITCODE)."
        }
    } finally {
        Pop-Location
    }

    & sc.exe config $ServiceName start= auto | Out-Null
    & sc.exe description $ServiceName "Dịch vụ đồng hành và bảo vệ trẻ em OpenGuard Kids" | Out-Null

    # Recovery: hai lần đầu tự khởi động lại agent, lần thứ ba trả DNS về cấu hình gốc để máy không mất mạng
    $restoreCmd = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$DnsScript`" -Action restore -DnsAddress $DnsAddress -BackupPath `"$BackupPath`""
    & sc.exe failure $ServiceName reset= 86400 actions= restart/5000/restart/10000/run/30000 command= $restoreCmd
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "[OGK-SVC] Không thể cấu hình 'sc.exe failure' cho $ServiceName (mã thoát $LASTEXITCODE)."
    }
    & sc.exe failureflag $ServiceName 1
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "[OGK-SVC] Không thể cấu hình 'sc.exe failureflag' cho $ServiceName (mã thoát $LASTEXITCODE)."
    }

    # Giao diện của trẻ do chính service mở trong phiên đăng nhập (agent/win_session.py), không cần khóa Run

    Write-Host "[OGK-SVC] Đã cài đặt service $ServiceName (auto-start + rollback DNS khi crash)."
}

function Start-OgkService {
    Assert-Administrator
    Start-Service -Name $ServiceName
    Write-Host "[OGK-SVC] Đã khởi động service $ServiceName."
}

function Stop-OgkService {
    Assert-Administrator
    $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($null -ne $svc -and $svc.Status -ne 'Stopped') {
        Stop-Service -Name $ServiceName -Force
        Write-Host "[OGK-SVC] Đã dừng service $ServiceName."
    } else {
        Write-Host "[OGK-SVC] Service $ServiceName hiện không chạy."
    }
    Invoke-DnsScript -DnsAction 'restore'
}

# Giao diện của trẻ chạy trong phiên đăng nhập nên vẫn mở sau khi service dừng
function Close-OgkWindows {
    Get-CimInstance Win32_Process |
        Where-Object { $_.Name -like 'python*' -and $_.CommandLine -match '-m agent\.(start|tray_ui)' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Restart-OgkService {
    Stop-OgkService
    Close-OgkWindows   # để service mở bản dùng code mới
    Start-OgkService
}

# Gỡ cài đặt hợp pháp (F4): máy chủ phải xác nhận mật khẩu phụ huynh trước khi gỡ
function Confirm-ParentPassword {
    Push-Location -LiteralPath $AgentDir
    try {
        $ticket = & $PythonExe -m agent.uninstall authorize
        if ($LASTEXITCODE -ne 0) {
            throw "Chưa xác nhận được phụ huynh nên không gỡ cài đặt. Máy cần có mạng tới máy chủ, hoặc phụ huynh bấm «Thu hồi» thiết bị trên dashboard trước."
        }
        return [string]($ticket | Select-Object -Last 1)
    } finally {
        Pop-Location
    }
}

function Complete-Uninstall {
    param([string]$Ticket)
    Push-Location -LiteralPath $AgentDir
    try {
        $env:OGK_UNINSTALL_TICKET = $Ticket
        & $PythonExe -m agent.uninstall finish
    } finally {
        Remove-Item Env:OGK_UNINSTALL_TICKET -ErrorAction SilentlyContinue
        Pop-Location
    }
}

function Uninstall-OgkService {
    Assert-Administrator
    $ticket = Confirm-ParentPassword
    $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($null -ne $svc) {
        if ($svc.Status -ne 'Stopped') {
            Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
        }
        Push-Location -LiteralPath $AgentDir
        try {
            & $PythonExe agent\win_service.py remove
        } finally {
            Pop-Location
        }

        $stillExists = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
        if ($null -ne $stillExists) {
            & sc.exe delete $ServiceName | Out-Null
        }
        Write-Host "[OGK-SVC] Đã gỡ cài đặt service $ServiceName."
    } else {
        Write-Host "[OGK-SVC] Service $ServiceName chưa được cài đặt."
    }
    Close-OgkWindows
    # Gỡ đăng ký tự khởi động Tray UI
    try {
        Remove-ItemProperty -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run" -Name "OpenGuardKidsTray" -ErrorAction SilentlyContinue
    } catch {
        Write-Warning "[OGK-SVC] Không thể gỡ mục tự khởi động Tray UI: $_"
    }

    Invoke-DnsScript -DnsAction 'restore'
    Complete-Uninstall -Ticket $ticket   # sau khi DNS đã trả về, để chắc chắn liên lạc được máy chủ
}

function Show-OgkServiceStatus {
    $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($null -ne $svc) {
        Write-Host "[OGK-SVC] Service ${ServiceName}: $($svc.Status) (StartType=$($svc.StartType))"
    } else {
        Write-Host "[OGK-SVC] Service ${ServiceName}: NotInstalled"
    }
    Invoke-DnsScript -DnsAction 'status'
}

switch ($Action) {
    'install'   { Install-OgkService }
    'start'     { Start-OgkService }
    'stop'      { Stop-OgkService }
    'restart'   { Restart-OgkService }
    'uninstall' { Uninstall-OgkService }
    'status'    { Show-OgkServiceStatus }
}
