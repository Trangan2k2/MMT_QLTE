# Quản lý cấu hình DNS hệ thống Windows cho OpenGuard Kids (OGK-Agent)
# Yêu cầu quyền Administrator khi chạy với -Action enable, restore hoặc watch.
# watch: chờ tiến trình agent (-OwnerPid) kết thúc vì bất kỳ lý do gì rồi trả DNS về như cũ nếu agent chưa kịp tự trả.
param(
    [ValidateSet('enable', 'restore', 'status', 'watch')]
    [string]$Action = 'status',
    [string]$DnsAddress = "127.0.0.1",
    [string]$BackupPath = "$env:ProgramData\OpenGuardKids\dns_backup.json",
    [int]$OwnerPid = 0,
    [switch]$EnableIpv6
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$OwnerPath = "$BackupPath.owner"   # PID của agent đang giữ DNS; không có tệp này nghĩa là DNS đã được trả về
$LockPath = "$BackupPath.lock"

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

# enable/restore/watch có thể chạy cùng lúc (đóng agent rồi mở lại ngay): khóa tệp để chỉ một script sửa DNS mỗi lúc.
# Windows tự nhả khóa khi tiến trình giữ nó chết. Quá 30 giây thì vẫn chạy tiếp, vì máy mất mạng còn tệ hơn.
function Invoke-WithDnsLock {
    param([Parameter(Mandatory = $true)][scriptblock]$Body)
    $dir = Split-Path -Parent $LockPath
    if (-not [string]::IsNullOrWhiteSpace($dir) -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    $lock = $null
    $deadline = (Get-Date).AddSeconds(30)
    while ($null -eq $lock) {
        try {
            $lock = [System.IO.File]::Open($LockPath, 'OpenOrCreate', 'ReadWrite', 'None')
        } catch {
            if ((Get-Date) -ge $deadline) {
                Write-Warning "[OGK-DNS] Không lấy được khóa ${LockPath}: $_"
                break
            }
            Start-Sleep -Milliseconds 200
        }
    }
    try {
        & $Body
    } finally {
        if ($null -ne $lock) {
            $lock.Dispose()
        }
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
    try {
        & ipconfig.exe /flushdns | Out-Null
    } catch {
        # Bỏ qua nếu ipconfig không khả dụng
    }
}

function Set-BrowserDohPolicy {
    param([bool]$DisableDoh)
    $policyPaths = @(
        "HKLM:\SOFTWARE\Policies\Google\Chrome",
        "HKLM:\SOFTWARE\Policies\Microsoft\Edge",
        "HKLM:\SOFTWARE\Policies\BraveSoftware\Brave",
        "HKLM:\SOFTWARE\Policies\CocCoc\Browser"
    )
    $managedSpecs = @(
        @{ Name = "DnsOverHttpsMode"; Value = "off"; Marker = "OgkManagedDoh"; Type = "String" },
        @{ Name = "BuiltInDnsClientEnabled"; Value = 0; Marker = "OgkManagedBuiltInDns"; Type = "DWord" },
        @{ Name = "QuicAllowed"; Value = 0; Marker = "OgkManagedQuic"; Type = "DWord" }
    )
    foreach ($p in $policyPaths) {
        try {
            if ($DisableDoh) {
                if (-not (Test-Path -LiteralPath $p)) {
                    New-Item -Path $p -Force | Out-Null
                }
                $existing = Get-ItemProperty -LiteralPath $p -ErrorAction SilentlyContinue
                foreach ($spec in $managedSpecs) {
                    $hasProp = ($null -ne $existing -and $null -ne $existing.PSObject.Properties[$spec.Name])
                    $isManaged = ($null -ne $existing -and $null -ne $existing.PSObject.Properties[$spec.Marker])
                    if (-not $hasProp -or $isManaged) {
                        New-ItemProperty -LiteralPath $p -Name $spec.Name -Value $spec.Value -PropertyType $spec.Type -Force | Out-Null
                        New-ItemProperty -LiteralPath $p -Name $spec.Marker -Value 1 -PropertyType "DWord" -Force | Out-Null
                    }
                }
            } else {
                if (Test-Path -LiteralPath $p) {
                    $existing = Get-ItemProperty -LiteralPath $p -ErrorAction SilentlyContinue
                    foreach ($spec in $managedSpecs) {
                        if ($null -ne $existing -and $null -ne $existing.PSObject.Properties[$spec.Marker]) {
                            Remove-ItemProperty -LiteralPath $p -Name $spec.Name -ErrorAction SilentlyContinue
                            Remove-ItemProperty -LiteralPath $p -Name $spec.Marker -ErrorAction SilentlyContinue
                        }
                    }
                }
            }
        } catch {
            # Bỏ qua nếu không thể cập nhật khóa Policy trình duyệt Chromium
        }
    }

    $ffPath = "HKLM:\SOFTWARE\Policies\Mozilla\Firefox\DNSOverHTTPS"
    try {
        if ($DisableDoh) {
            if (-not (Test-Path -LiteralPath $ffPath)) {
                New-Item -Path $ffPath -Force | Out-Null
            }
            $ffExisting = Get-ItemProperty -LiteralPath $ffPath -ErrorAction SilentlyContinue
            $ffHasEnabled = ($null -ne $ffExisting -and $null -ne $ffExisting.PSObject.Properties['Enabled'])
            $ffManaged = ($null -ne $ffExisting -and $null -ne $ffExisting.PSObject.Properties['OgkManagedDoh'])
            if (-not $ffHasEnabled -or $ffManaged) {
                New-ItemProperty -LiteralPath $ffPath -Name "Enabled" -Value 0 -PropertyType "DWord" -Force | Out-Null
                New-ItemProperty -LiteralPath $ffPath -Name "Locked" -Value 1 -PropertyType "DWord" -Force | Out-Null
                New-ItemProperty -LiteralPath $ffPath -Name "OgkManagedDoh" -Value 1 -PropertyType "DWord" -Force | Out-Null
            }
        } else {
            if (Test-Path -LiteralPath $ffPath) {
                $ffExisting = Get-ItemProperty -LiteralPath $ffPath -ErrorAction SilentlyContinue
                if ($null -ne $ffExisting -and $null -ne $ffExisting.PSObject.Properties['OgkManagedDoh']) {
                    Remove-ItemProperty -LiteralPath $ffPath -Name "Enabled" -ErrorAction SilentlyContinue
                    Remove-ItemProperty -LiteralPath $ffPath -Name "Locked" -ErrorAction SilentlyContinue
                    Remove-ItemProperty -LiteralPath $ffPath -Name "OgkManagedDoh" -ErrorAction SilentlyContinue
                }
            }
        }
    } catch {
        # Bỏ qua nếu không thể cập nhật khóa Policy Firefox
    }

    # Gỡ sạch các key DNSClient/Dnscache cũ nếu từng được bản trước tạo để tránh DNS_PROBE_FINISHED_BAD_CONFIG
    if (-not $DisableDoh) {
        $dnsClientPolicy = "HKLM:\SOFTWARE\Policies\Microsoft\Windows NT\DNSClient"
        try {
            if (Test-Path -LiteralPath $dnsClientPolicy) {
                $dcExisting = Get-ItemProperty -LiteralPath $dnsClientPolicy -ErrorAction SilentlyContinue
                if ($null -ne $dcExisting -and $null -ne $dcExisting.PSObject.Properties['OgkManagedSmartDns']) {
                    Remove-ItemProperty -LiteralPath $dnsClientPolicy -Name "DisableSmartNameResolution" -ErrorAction SilentlyContinue
                    Remove-ItemProperty -LiteralPath $dnsClientPolicy -Name "OgkManagedSmartDns" -ErrorAction SilentlyContinue
                }
            }
        } catch {
            # Bỏ qua lỗi dọn Policy DNSClient
        }
        $dnscacheParams = "HKLM:\SYSTEM\CurrentControlSet\Services\Dnscache\Parameters"
        try {
            if (Test-Path -LiteralPath $dnscacheParams) {
                $dnExisting = Get-ItemProperty -LiteralPath $dnscacheParams -ErrorAction SilentlyContinue
                if ($null -ne $dnExisting -and $null -ne $dnExisting.PSObject.Properties['OgkManagedAutoDoh']) {
                    Remove-ItemProperty -LiteralPath $dnscacheParams -Name "EnableAutoDoh" -ErrorAction SilentlyContinue
                    Remove-ItemProperty -LiteralPath $dnscacheParams -Name "OgkManagedAutoDoh" -ErrorAction SilentlyContinue
                }
            }
        } catch {
            # Bỏ qua lỗi dọn Dnscache EnableAutoDoh
        }
    }
}

function Set-DohFirewallRules {
    param([bool]$EnableBlock)
    $tcpRuleName = "OGK-Block-DoH-TCP443"
    $udpRuleName = "OGK-Block-DoH-UDP443"
    $dohIps = @(
        "8.8.8.8", "8.8.4.4",
        "1.1.1.1", "1.0.0.1",
        "104.16.248.249", "104.16.249.249",
        "9.9.9.9", "149.112.112.112",
        "208.67.222.222", "208.67.220.220",
        "2001:4860:4860::8888", "2001:4860:4860::8844",
        "2606:4700:4700::1111", "2606:4700:4700::1001",
        "2620:fe::fe", "2620:fe::9"
    )
    try {
        Remove-NetFirewallRule -DisplayName $tcpRuleName -ErrorAction SilentlyContinue
        Remove-NetFirewallRule -DisplayName $udpRuleName -ErrorAction SilentlyContinue
        if ($EnableBlock) {
            New-NetFirewallRule -DisplayName $tcpRuleName -Direction Outbound -Action Block -Protocol TCP -RemotePort 443,853 -RemoteAddress $dohIps -ErrorAction Stop | Out-Null
            New-NetFirewallRule -DisplayName $udpRuleName -Direction Outbound -Action Block -Protocol UDP -RemotePort 443,853 -RemoteAddress $dohIps -ErrorAction Stop | Out-Null
            Write-Host "[OGK-DNS] Đã bật Firewall chặn DoH/DoT cổng 443/853 tới các Public Resolver."
        } else {
            Write-Host "[OGK-DNS] Đã gỡ Firewall rule chặn DoH/DoT."
        }
    } catch {
        Write-Warning "[OGK-DNS] Không thể cập nhật Firewall rule chặn DoH/DoT: $_"
    }
}

function New-DnsBackupEntry {
    param([Parameter(Mandatory = $true)]$Adapter)
    $guid = [string]$Adapter.InterfaceGuid
    $nameServer = Get-RegistryNameServer -InterfaceGuid $guid
    $isStatic = -not [string]::IsNullOrWhiteSpace($nameServer)
    if ($isStatic) {
        $candidates = @($nameServer -split '[,\s]+')
    } else {
        $dnsInfo = @(Get-DnsClientServerAddress -InterfaceIndex $Adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue)
        $candidates = @($dnsInfo | Where-Object { $null -ne $_ -and $null -ne $_.ServerAddresses } | ForEach-Object { $_.ServerAddresses })
    }
    $servers = @($candidates | Where-Object {
        -not [string]::IsNullOrWhiteSpace($_) -and $_ -ne $DnsAddress -and $_ -ne "127.0.0.1" -and $_ -ne "::1"
    })
    return [PSCustomObject]@{
        InterfaceAlias  = [string]$Adapter.Name
        InterfaceIndex  = [int]$Adapter.ifIndex
        InterfaceGuid   = $guid
        IsStatic        = [bool]($isStatic -and $servers.Count -gt 0)
        ServerAddresses = [string[]]$servers
    }
}

function Enable-OgkDns {
    Assert-Administrator
    $adapters = @(Get-UpAdapters)
    if ($adapters.Count -eq 0) {
        Write-Host "[OGK-DNS] Không tìm thấy network adapter nào đang Up."
        return
    }

    # Giữ nguyên các mục backup đã có (tránh ghi đè DNS gốc bằng 127.0.0.1), chỉ bổ sung card mạng mới
    $backupEntries = @()
    if (Test-Path -LiteralPath $BackupPath) {
        $saved = Get-Content -LiteralPath $BackupPath -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($entry in @($saved.adapters)) {
            if ($null -ne $entry) {
                $backupEntries += [PSCustomObject]@{
                    InterfaceAlias  = [string]$entry.InterfaceAlias
                    InterfaceIndex  = [int]$entry.InterfaceIndex
                    InterfaceGuid   = [string]$entry.InterfaceGuid
                    IsStatic        = [bool]$entry.IsStatic
                    ServerAddresses = [string[]]@($entry.ServerAddresses | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) })
                }
            }
        }
    }
    $knownGuids = @($backupEntries | ForEach-Object { $_.InterfaceGuid })
    $newAdapters = @($adapters | Where-Object { $knownGuids -notcontains [string]$_.InterfaceGuid })
    if ($newAdapters.Count -gt 0) {
        foreach ($adapter in $newAdapters) {
            $backupEntries += New-DnsBackupEntry -Adapter $adapter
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

    # Ghi chủ sở hữu trước khi đổi DNS: agent bị tắt giữa chừng thì tiến trình canh vẫn biết phải trả lại
    if ($OwnerPid -gt 0) {
        Set-Content -LiteralPath $OwnerPath -Value $OwnerPid -Encoding ASCII
    }

    $configuredCount = 0
    foreach ($adapter in $adapters) {
        $v4Ok = $false
        try {
            Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ServerAddresses @($DnsAddress) -ErrorAction Stop
            $configuredCount++
            $v4Ok = $true
        } catch {
            Write-Warning "[OGK-DNS] Không đặt được IPv4 DNS cho adapter '$($adapter.Name)': $_"
        }
        if ($v4Ok -and $EnableIpv6) {
            try {
                Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ServerAddresses @("::1") -ErrorAction SilentlyContinue
                Write-Host "[OGK-DNS] Đã đặt DNS adapter '$($adapter.Name)' -> $DnsAddress (IPv6 -> ::1)"
            } catch {
                Write-Host "[OGK-DNS] Đã đặt DNS adapter '$($adapter.Name)' -> $DnsAddress"
            }
        } elseif ($v4Ok) {
            Write-Host "[OGK-DNS] Đã đặt DNS adapter '$($adapter.Name)' -> $DnsAddress"
        }
    }
    if ($configuredCount -eq 0) {
        throw "Không thể cấu hình DNS 127.0.0.1 cho bất kỳ network adapter nào đang Up."
    }
    Set-BrowserDohPolicy -DisableDoh $true
    Set-DohFirewallRules -EnableBlock $true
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
            if ($null -eq $entry) {
                continue
            }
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
                    $v6Info = @(Get-DnsClientServerAddress -InterfaceIndex $target.ifIndex -AddressFamily IPv6 -ErrorAction SilentlyContinue)
                    $v6Servers = @($v6Info | Where-Object { $null -ne $_ -and $null -ne $_.ServerAddresses } | ForEach-Object { $_.ServerAddresses })
                    if ($v6Servers -contains "::1") {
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

        # Fallback: reset thêm các adapter khác nếu vẫn còn trỏ về $DnsAddress / 127.0.0.1 / ::1
        foreach ($adapter in @(Get-NetAdapter -ErrorAction SilentlyContinue)) {
            $dnsInfo4 = @(Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue)
            $dnsServers4 = @($dnsInfo4 | Where-Object { $null -ne $_ -and $null -ne $_.ServerAddresses } | ForEach-Object { $_.ServerAddresses })
            $dnsInfo6 = @(Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv6 -ErrorAction SilentlyContinue)
            $dnsServers6 = @($dnsInfo6 | Where-Object { $null -ne $_ -and $null -ne $_.ServerAddresses } | ForEach-Object { $_.ServerAddresses })
            if (($dnsServers4 -contains $DnsAddress) -or ($dnsServers4 -contains "127.0.0.1") -or ($dnsServers6 -contains "::1")) {
                Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ResetServerAddresses -ErrorAction SilentlyContinue
                Write-Host "[OGK-DNS] Fallback reset DHCP DNS cho '$($adapter.Name)'."
            }
        }

        Remove-Item -LiteralPath $BackupPath -Force
        Write-Host "[OGK-DNS] Đã xóa file backup $BackupPath"
    } else {
        Write-Host "[OGK-DNS] Không tìm thấy file backup tại $BackupPath; thực hiện fallback reset DHCP."
        foreach ($adapter in @(Get-NetAdapter -ErrorAction SilentlyContinue)) {
            $dnsInfo4 = @(Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue)
            $dnsServers4 = @($dnsInfo4 | Where-Object { $null -ne $_ -and $null -ne $_.ServerAddresses } | ForEach-Object { $_.ServerAddresses })
            $dnsInfo6 = @(Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv6 -ErrorAction SilentlyContinue)
            $dnsServers6 = @($dnsInfo6 | Where-Object { $null -ne $_ -and $null -ne $_.ServerAddresses } | ForEach-Object { $_.ServerAddresses })
            if (($dnsServers4 -contains $DnsAddress) -or ($dnsServers4 -contains "127.0.0.1") -or ($dnsServers6 -contains "::1")) {
                Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ResetServerAddresses -ErrorAction SilentlyContinue
                Write-Host "[OGK-DNS] Đã reset DHCP DNS cho '$($adapter.Name)'."
            }
        }
    }

    Set-BrowserDohPolicy -DisableDoh $false
    Set-DohFirewallRules -EnableBlock $false
    Clear-LocalDnsCache
    Remove-Item -LiteralPath $OwnerPath -Force -ErrorAction SilentlyContinue
}

function Watch-OgkOwner {
    Assert-Administrator
    if ($OwnerPid -le 0) {
        throw "Thao tác 'watch' cần -OwnerPid."
    }
    $proc = Get-Process -Id $OwnerPid -ErrorAction SilentlyContinue
    if ($null -ne $proc) {
        $proc.WaitForExit()
    }
    Invoke-WithDnsLock {
        $owner = ""
        if (Test-Path -LiteralPath $OwnerPath) {
            $owner = ([string](Get-Content -LiteralPath $OwnerPath -Raw)).Trim()
        }
        # Khác PID: agent đã tự trả DNS, hoặc một agent mới đang dùng -> không đụng vào
        if ($owner -eq [string]$OwnerPid) {
            Restore-OgkDns
        }
    }
}

function Show-OgkDnsStatus {
    $hasBackup = Test-Path -LiteralPath $BackupPath
    Write-Host "[OGK-DNS] Backup active: $hasBackup ($BackupPath)"
    foreach ($adapter in @(Get-UpAdapters)) {
        $guid = [string]$adapter.InterfaceGuid
        $nameServer = Get-RegistryNameServer -InterfaceGuid $guid
        $mode = if ([string]::IsNullOrWhiteSpace($nameServer)) { "DHCP" } else { "Static" }
        $dnsInfo = @(Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue)
        $serverList = @($dnsInfo | Where-Object { $null -ne $_ -and $null -ne $_.ServerAddresses } | ForEach-Object { $_.ServerAddresses })
        $servers = if ($serverList.Count -gt 0) {
            ($serverList -join ', ')
        } else {
            "(none)"
        }
        Write-Host ("  - {0} (ifIndex={1}, Mode={2}): {3}" -f $adapter.Name, $adapter.ifIndex, $mode, $servers)
    }
}

switch ($Action) {
    'enable'  { Invoke-WithDnsLock { Enable-OgkDns } }
    'restore' { Invoke-WithDnsLock { Restore-OgkDns } }
    'watch'   { Watch-OgkOwner }
    'status'  { Show-OgkDnsStatus }
}
