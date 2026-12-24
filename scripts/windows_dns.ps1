# Quản lý cấu hình DNS hệ thống Windows cho OpenGuard Kids (OGK-Agent)
# Yêu cầu quyền Administrator khi chạy với -Action enable hoặc -Action restore.
param(
    [ValidateSet('enable', 'restore', 'status')]
    [string]$Action = 'status',
    [string]$DnsAddress = "127.0.0.1",
    [string]$BackupPath = "$env:ProgramData\OpenGuardKids\dns_backup.json"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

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

function Get-RegistryNameServer {
    param(
        [Parameter(Mandatory = $true)]
        [string]$InterfaceGuid
    )
    $regPath = "HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\$InterfaceGuid"
    if (-not (Test-Path -LiteralPath $regPath)) {
        return ""
    }
    $props = Get-ItemProperty -LiteralPath $regPath -ErrorAction SilentlyContinue
    if ($null -eq $props -or $null -eq $props.PSObject.Properties['NameServer']) {
        return ""
    }
    return ([string]$props.NameServer).Trim()
}

function Get-UpAdapters {
    return @(Get-NetAdapter | Where-Object { $_.Status -eq 'Up' })
}

function Clear-LocalDnsCache {
    try {
        Clear-DnsClientCache -ErrorAction SilentlyContinue
    } catch {
        # Bỏ qua nếu cmdlet không khả dụng trên phiên bản Windows cũ
    }
}

function Set-BrowserDohPolicy {
    param([bool]$DisableDoh)
    $policyPaths = @(
        "HKLM:\SOFTWARE\Policies\Google\Chrome",
        "HKLM:\SOFTWARE\Policies\Microsoft\Edge",
        "HKLM:\SOFTWARE\Policies\BraveSoftware\Brave"
    )
    foreach ($p in $policyPaths) {
        try {
            if ($DisableDoh) {
                if (-not (Test-Path -LiteralPath $p)) {
                    New-Item -Path $p -Force | Out-Null
                }
                $existing = Get-ItemProperty -LiteralPath $p -ErrorAction SilentlyContinue
                if ($null -eq $existing -or $null -eq $existing.PSObject.Properties['DnsOverHttpsMode']) {
                    Set-ItemProperty -LiteralPath $p -Name "DnsOverHttpsMode" -Value "off"
                    Set-ItemProperty -LiteralPath $p -Name "OgkManagedDoh" -Value 1
                }
            } else {
                if (Test-Path -LiteralPath $p) {
                    $existing = Get-ItemProperty -LiteralPath $p -ErrorAction SilentlyContinue
                    if ($null -ne $existing -and $null -ne $existing.PSObject.Properties['OgkManagedDoh']) {
                        Remove-ItemProperty -LiteralPath $p -Name "DnsOverHttpsMode" -ErrorAction SilentlyContinue
                        Remove-ItemProperty -LiteralPath $p -Name "OgkManagedDoh" -ErrorAction SilentlyContinue
                    }
                }
            }
        } catch {
            # Bỏ qua nếu không thể cập nhật khóa Policy trình duyệt
        }
    }
}

function Enable-OgkDns {
    Assert-Administrator
    $adapters = Get-UpAdapters
    if ($adapters.Count -eq 0) {
        Write-Host "[OGK-DNS] Không tìm thấy network adapter nào đang Up."
        return
    }

    # Chỉ ghi backup mới nếu chưa có backup đang active để tránh ghi đè DNS gốc bằng 127.0.0.1
    if (-not (Test-Path -LiteralPath $BackupPath)) {
        $backupEntries = @()
        foreach ($adapter in $adapters) {
            $guid = [string]$adapter.InterfaceGuid
            $nameServer = Get-RegistryNameServer -InterfaceGuid $guid
            $isStatic = -not [string]::IsNullOrWhiteSpace($nameServer)
            $currentServers = @()
            if ($isStatic) {
                $currentServers = @($nameServer -split '[,\s]+' | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
            } else {
                $dnsInfo = Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
                if ($null -ne $dnsInfo -and $null -ne $dnsInfo.ServerAddresses) {
                    $currentServers = @($dnsInfo.ServerAddresses)
                }
            }

            $backupEntries += [PSCustomObject]@{
                InterfaceAlias  = [string]$adapter.Name
                InterfaceIndex  = [int]$adapter.ifIndex
                InterfaceGuid   = $guid
                IsStatic        = [bool]$isStatic
                ServerAddresses = $currentServers
            }
        }

        $backupDir = Split-Path -Parent $BackupPath
        if (-not [string]::IsNullOrWhiteSpace($backupDir) -and -not (Test-Path -LiteralPath $backupDir)) {
            New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
        }

        $payload = [PSCustomObject]@{
            created_at  = (Get-Date).ToUniversalTime().ToString('o')
            dns_address = $DnsAddress
            adapters    = $backupEntries
        }
        $payload | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $BackupPath -Encoding UTF8
        Write-Host "[OGK-DNS] Đã lưu backup DNS gốc vào $BackupPath"
    } else {
        Write-Host "[OGK-DNS] Đã tồn tại backup active tại $BackupPath (giữ nguyên DNS gốc)."
    }

    foreach ($adapter in $adapters) {
        Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ServerAddresses @($DnsAddress)
        try {
            Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ServerAddresses @("::1") -ErrorAction SilentlyContinue
        } catch {
            # Bỏ qua nếu adapter không bật IPv6
        }
        Write-Host "[OGK-DNS] Đã đặt DNS adapter '$($adapter.Name)' -> $DnsAddress (IPv6 -> ::1)"
    }
    Set-BrowserDohPolicy -DisableDoh $true
    Clear-LocalDnsCache
}

function Restore-OgkDns {
    Assert-Administrator
    $restoredIndices = @{}

    if (Test-Path -LiteralPath $BackupPath) {
        $raw = Get-Content -LiteralPath $BackupPath -Raw -Encoding UTF8
        $backup = $raw | ConvertFrom-Json
        $currentAdapters = @(Get-NetAdapter -ErrorAction SilentlyContinue)

        foreach ($entry in @($backup.adapters)) {
            $target = $currentAdapters | Where-Object {
                ($entry.InterfaceGuid -and ([string]$_.InterfaceGuid -eq [string]$entry.InterfaceGuid)) -or
                ($_.ifIndex -eq [int]$entry.InterfaceIndex)
            } | Select-Object -First 1

            if ($null -eq $target) {
                continue
            }

            $restoredIndices[[int]$target.ifIndex] = $true
            $savedAddresses = @($entry.ServerAddresses | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) })
            if ($entry.IsStatic -and $savedAddresses.Count -gt 0) {
                Set-DnsClientServerAddress -InterfaceIndex $target.ifIndex -ServerAddresses $savedAddresses
                try {
                    $v6Info = Get-DnsClientServerAddress -InterfaceIndex $target.ifIndex -AddressFamily IPv6 -ErrorAction SilentlyContinue
                    if ($null -ne $v6Info -and $v6Info.ServerAddresses -contains "::1") {
                        Set-DnsClientServerAddress -InterfaceIndex $target.ifIndex -ResetServerAddresses -ErrorAction SilentlyContinue
                        Set-DnsClientServerAddress -InterfaceIndex $target.ifIndex -ServerAddresses $savedAddresses
                    }
                } catch {
                    # Bỏ qua lỗi IPv6
                }
                Write-Host "[OGK-DNS] Đã khôi phục DNS tĩnh cho '$($target.Name)': $($savedAddresses -join ', ')"
            } else {
                Set-DnsClientServerAddress -InterfaceIndex $target.ifIndex -ResetServerAddresses
                Write-Host "[OGK-DNS] Đã khôi phục DHCP DNS cho '$($target.Name)'."
            }
        }

        # Fallback: reset thêm các adapter đang Up khác nếu vẫn còn trỏ về $DnsAddress
        foreach ($adapter in (Get-UpAdapters)) {
            if ($restoredIndices.ContainsKey([int]$adapter.ifIndex)) {
                continue
            }
            $dnsInfo = Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
            if ($null -ne $dnsInfo -and $dnsInfo.ServerAddresses -contains $DnsAddress) {
                Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ResetServerAddresses
                Write-Host "[OGK-DNS] Fallback reset DHCP DNS cho '$($adapter.Name)'."
            }
        }

        Remove-Item -LiteralPath $BackupPath -Force
        Write-Host "[OGK-DNS] Đã xóa file backup $BackupPath"
    } else {
        Write-Host "[OGK-DNS] Không tìm thấy file backup tại $BackupPath; thực hiện fallback reset DHCP."
        foreach ($adapter in (Get-UpAdapters)) {
            $dnsInfo = Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
            if ($null -ne $dnsInfo -and $dnsInfo.ServerAddresses -contains $DnsAddress) {
                Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ResetServerAddresses
                Write-Host "[OGK-DNS] Đã reset DHCP DNS cho '$($adapter.Name)'."
            }
        }
    }

    Set-BrowserDohPolicy -DisableDoh $false
    Clear-LocalDnsCache
}

function Show-OgkDnsStatus {
    $hasBackup = Test-Path -LiteralPath $BackupPath
    Write-Host "[OGK-DNS] Backup active: $hasBackup ($BackupPath)"
    foreach ($adapter in (Get-UpAdapters)) {
        $guid = [string]$adapter.InterfaceGuid
        $nameServer = Get-RegistryNameServer -InterfaceGuid $guid
        $mode = if ([string]::IsNullOrWhiteSpace($nameServer)) { "DHCP" } else { "Static" }
        $dnsInfo = Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
        $servers = if ($null -ne $dnsInfo -and $dnsInfo.ServerAddresses) {
            ($dnsInfo.ServerAddresses -join ', ')
        } else {
            "(none)"
        }
        Write-Host ("  - {0} (ifIndex={1}, Mode={2}): {3}" -f $adapter.Name, $adapter.ifIndex, $mode, $servers)
    }
}

switch ($Action) {
    'enable'  { Enable-OgkDns }
    'restore' { Restore-OgkDns }
    'status'  { Show-OgkDnsStatus }
}
