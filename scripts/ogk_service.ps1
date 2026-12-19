# Quản lý vòng đời Windows Service 'OGKService' cho OpenGuard Kids
# Hỗ trợ: install, start, stop, uninstall, status
param(
    [ValidateSet('install', 'start', 'stop', 'uninstall', 'status')]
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
        & $PythonExe -m agent.service --startup auto install
        if ($LASTEXITCODE -ne 0) {
            throw "Không thể đăng ký service $ServiceName bằng '$PythonExe -m agent.service --startup auto install' (mã thoát $LASTEXITCODE)."
        }
    } finally {
        Pop-Location
    }

    & sc.exe config $ServiceName start= auto | Out-Null
    & sc.exe description $ServiceName "Dịch vụ đồng hành và bảo vệ trẻ em OpenGuard Kids" | Out-Null

    # Cấu hình recovery để tự động rollback DNS về DHCP khi service gặp sự cố / crash
    $restoreCmd = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$DnsScript`" -Action restore -DnsAddress $DnsAddress -BackupPath `"$BackupPath`""
    & sc.exe failure $ServiceName reset= 86400 actions= run/5000/run/10000/run/30000 command= $restoreCmd
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "[OGK-SVC] Không thể cấu hình 'sc.exe failure' cho $ServiceName (mã thoát $LASTEXITCODE)."
    }
    & sc.exe failureflag $ServiceName 1
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "[OGK-SVC] Không thể cấu hình 'sc.exe failureflag' cho $ServiceName (mã thoát $LASTEXITCODE)."
    }

    # Đăng ký tự mở giao diện minh bạch Tray UI khi người dùng đăng nhập Windows
    $runKey = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
    $trayCmd = "`"$PythonExe`" -m agent.start --tray-only --data-dir `"$env:ProgramData\OpenGuardKids`""
    try {
        Set-ItemProperty -Path $runKey -Name "OpenGuardKidsTray" -Value $trayCmd -ErrorAction Stop
        Write-Host "[OGK-SVC] Đã đăng ký tự khởi động Tray UI (OpenGuardKidsTray)."
    } catch {
        Write-Warning "[OGK-SVC] Không thể đăng ký tự khởi động Tray UI: $_"
    }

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

function Uninstall-OgkService {
    Assert-Administrator
    $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($null -ne $svc) {
        if ($svc.Status -ne 'Stopped') {
            Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
        }
        Push-Location -LiteralPath $AgentDir
        try {
            & $PythonExe -m agent.service remove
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
    # Gỡ đăng ký tự khởi động Tray UI
    try {
        Remove-ItemProperty -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run" -Name "OpenGuardKidsTray" -ErrorAction SilentlyContinue
    } catch {
        Write-Warning "[OGK-SVC] Không thể gỡ mục tự khởi động Tray UI: $_"
    }

    Invoke-DnsScript -DnsAction 'restore'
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
    'uninstall' { Uninstall-OgkService }
    'status'    { Show-OgkServiceStatus }
}
