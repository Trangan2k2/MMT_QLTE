# Kiểm thử ca A3 trên máy của bé (máy B): lọc DNS có làm mất mạng không, và đóng agent thì mạng có trở lại không.
#
# Cách chạy: mở PowerShell bằng "Run as administrator", vào thư mục dự án rồi chạy:
#   powershell -ExecutionPolicy Bypass -File .\scripts\test_a3.ps1 -Server http://IP_MAY_A:8000
#
# Script tự tắt agent cũ, trả DNS về như cũ, mở agent mới và kiểm tra. Bạn chỉ cần làm theo các dòng [LÀM].
# Kết quả được ghi vào tệp a3_ket_qua_*.txt trong thư mục dự án; nếu có dòng HỎNG, hãy gửi lại tệp đó.
param(
    [string]$Server = "",      # bỏ trống nếu máy đã ghép đôi
    [int]$Minutes = 5          # thời gian theo dõi khi agent đang chạy
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
$AllowedSites = @('vnexpress.net', 'wikipedia.org')
$BlockedSite = 'youtube.com'
$IpcPort = 47831
$Results = New-Object System.Collections.ArrayList

function Add-Result([string]$Name, [bool]$Ok, [string]$Detail = "") {
    [void]$Results.Add([PSCustomObject]@{ Name = $Name; Ok = $Ok })
    $label = if ($Ok) { 'ĐẠT ' } else { 'HỎNG' }
    $color = if ($Ok) { 'Green' } else { 'Red' }
    Write-Host ("[{0}] {1} {2}" -f $label, $Name, $Detail) -ForegroundColor $color
}

function New-DnsQuery([string]$Name) {
    $bytes = New-Object System.Collections.Generic.List[byte]
    $bytes.AddRange([byte[]](0x4F, 0x47, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    foreach ($label in $Name.Split('.')) {
        $bytes.Add([byte]$label.Length)
        $bytes.AddRange([Text.Encoding]::ASCII.GetBytes($label))
    }
    $bytes.AddRange([byte[]](0, 0, 1, 0, 1))
    return , $bytes.ToArray()
}

# Hỏi thẳng proxy: OK, NXDOMAIN (bị chặn), SERVFAIL (proxy sống nhưng không hỏi được DNS ngoài), TIMEOUT (proxy không trả lời)
function Get-ProxyAnswer([string]$Name, [int]$Port = 53) {
    $udp = New-Object System.Net.Sockets.UdpClient
    try {
        $udp.Client.ReceiveTimeout = 8000
        $udp.Connect('127.0.0.1', $Port)
        $query = New-DnsQuery $Name
        [void]$udp.Send($query, $query.Length)
        $from = New-Object System.Net.IPEndPoint([System.Net.IPAddress]::Any, 0)
        $answer = $udp.Receive([ref]$from)
        switch ($answer[3] -band 15) {
            0 { return 'OK' }
            2 { return 'SERVFAIL' }
            3 { return 'NXDOMAIN' }
            default { return "RCODE$_" }
        }
    } catch {
        return 'TIMEOUT'
    } finally {
        $udp.Close()
    }
}

# Gửi truy vấn rồi đóng cổng ngay, không chờ trả lời: đây là tình huống khiến Windows báo lỗi 10054 cho proxy
function Send-AbandonedQueries([int]$Count = 20, [int]$Port = 53) {
    $query = New-DnsQuery $AllowedSites[0]
    for ($i = 0; $i -lt $Count; $i++) {
        $udp = New-Object System.Net.Sockets.UdpClient
        try {
            $udp.Connect('127.0.0.1', $Port)
            [void]$udp.Send($query, $query.Length)
        } finally {
            $udp.Close()
        }
    }
}

function Get-LoopbackDnsAdapters {
    $up = @(Get-NetAdapter | Where-Object { $_.Status -eq 'Up' } | ForEach-Object { $_.ifIndex })
    return @(Get-DnsClientServerAddress | Where-Object {
        $up -contains $_.InterfaceIndex -and
        ($_.ServerAddresses -contains '127.0.0.1' -or $_.ServerAddresses -contains '::1')
    } | ForEach-Object { $_.InterfaceAlias } | Select-Object -Unique)
}

function Test-SystemDns {
    foreach ($site in $AllowedSites) {
        Clear-DnsClientCache
        try {
            [void](Resolve-DnsName -Name $site -Type A -DnsOnly -ErrorAction Stop)
        } catch {
            return $false
        }
    }
    return $true
}

function Get-AgentProcesses {
    $ids = @(Get-NetTCPConnection -LocalPort $IpcPort -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })
    $ids += @(Get-NetUDPEndpoint -LocalPort 53 -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })
    return @($ids | Select-Object -Unique | ForEach-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
}

function Reset-Agent {
    Stop-Service OGKService -Force -ErrorAction SilentlyContinue
    foreach ($proc in @(Get-AgentProcesses)) {
        if ($proc.ProcessName -like 'python*') {
            Write-Host "Tắt agent còn chạy: $($proc.ProcessName) (PID $($proc.Id))"
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        } else {
            Write-Host "Cổng của agent đang bị '$($proc.ProcessName)' (PID $($proc.Id)) giữ; script không tắt tiến trình này." -ForegroundColor Yellow
        }
    }
    Start-Sleep -Seconds 2
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'windows_dns.ps1') -Action restore | Out-Host
    Start-Sleep -Seconds 3
}

function Show-Diagnostics {
    Write-Host "`n--- Thông tin chẩn đoán ---"
    foreach ($p in @(Get-AgentProcesses)) { Write-Host "Tiến trình giữ cổng ${IpcPort}/53: $($p.ProcessName) (PID $($p.Id))" }
    foreach ($e in @(Get-NetUDPEndpoint -LocalPort 53 -ErrorAction SilentlyContinue)) { Write-Host "UDP 53: $($e.LocalAddress) (PID $($e.OwningProcess))" }
    foreach ($d in @(Get-DnsClientServerAddress -AddressFamily IPv4)) { Write-Host "DNS của '$($d.InterfaceAlias)': $($d.ServerAddresses -join ', ')" }
}

function Invoke-A3Test {
    Write-Host "`n=== 1. Dọn agent cũ ===" -ForegroundColor Cyan
    Reset-Agent
    $newCode = [bool](Select-String -LiteralPath (Join-Path $Root 'agent\dns_proxy.py') -Pattern '_survive_socket_error' -Quiet)
    Add-Result 'Máy này đang dùng mã đã sửa' $newCode
    $online = Test-SystemDns
    Add-Result 'Có mạng trước khi bật agent' $online
    if (-not ($newCode -and $online)) {
        Write-Host 'Dừng: hãy chép mã mới hoặc sửa mạng trước rồi chạy lại.' -ForegroundColor Yellow
        return
    }

    Write-Host "`n=== 2. Bật agent ===" -ForegroundColor Cyan
    $python = Join-Path $Root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) { $python = 'python' }
    $command = "& '$($python.Replace("'", "''"))' -u -m agent.start"
    if ($Server) { $command += " --server '$($Server.Replace("'", "''"))'" }
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
    Start-Process powershell.exe -WorkingDirectory $Root -ArgumentList '-NoProfile', '-NoExit', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $encoded
    Write-Host '[LÀM] Agent mở trong một cửa sổ PowerShell mới. Nếu nó hỏi mã ghép đôi thì nhập mã. Script chờ tối đa 5 phút.' -ForegroundColor Yellow
    $deadline = (Get-Date).AddMinutes(5)
    while (@(Get-LoopbackDnsAdapters).Count -eq 0 -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
    $dnsOn = @(Get-LoopbackDnsAdapters).Count -gt 0
    Add-Result 'Agent đã trỏ DNS Windows về 127.0.0.1' $dnsOn
    if (-not $dnsOn) { return }
    Start-Sleep -Seconds 5

    Write-Host "`n=== 3. Kiểm tra lọc DNS ===" -ForegroundColor Cyan
    foreach ($site in $AllowedSites) {
        $answer = Get-ProxyAnswer $site
        Add-Result "$site mở được" ($answer -eq 'OK') "(proxy trả: $answer)"
    }
    $answer = Get-ProxyAnswer $BlockedSite
    Add-Result "$BlockedSite bị chặn" ($answer -eq 'NXDOMAIN') "(proxy trả: $answer)"

    Write-Host "`n=== 4. Gây lại lỗi và theo dõi $Minutes phút ===" -ForegroundColor Cyan
    Write-Host "[LÀM] Trong lúc chờ, mở trình duyệt: vào vnexpress.net, rồi youtube.com, rồi vài trang được phép khác." -ForegroundColor Yellow
    $deadline = (Get-Date).AddMinutes($Minutes)
    $failure = ''
    do {
        Send-AbandonedQueries
        Start-Sleep -Seconds 3
        foreach ($site in $AllowedSites) {
            $answer = Get-ProxyAnswer $site
            if ($answer -ne 'OK') { $failure = "$site -> $answer lúc $(Get-Date -Format HH:mm:ss)" }
        }
        if (-not $failure -and -not (Test-SystemDns)) { $failure = "Windows không phân giải được tên miền lúc $(Get-Date -Format HH:mm:ss)" }
        if ($failure) { break }
        Write-Host "  $(Get-Date -Format HH:mm:ss) vẫn bình thường"
        Start-Sleep -Seconds 12
    } while ((Get-Date) -lt $deadline)
    Add-Result 'Mạng không chết khi agent đang chạy' (-not $failure) $failure
    if ($failure) { Show-Diagnostics }
    $browser = Read-Host '[LÀM] Trên trình duyệt, YouTube bị chặn và các trang được phép vẫn mở được? (c = có, k = không)'
    Add-Result 'Trình duyệt chạy đúng (người thử xác nhận)' ($browser.Trim() -match '^(c|y)')

    Write-Host "`n=== 5. Đóng agent ===" -ForegroundColor Cyan
    Write-Host '[LÀM] Bấm X để đóng cửa sổ PowerShell đang chạy agent (không phải cửa sổ này).' -ForegroundColor Yellow
    [void](Read-Host 'Đóng xong thì bấm Enter')
    $deadline = (Get-Date).AddSeconds(30)
    do {
        Start-Sleep -Seconds 2
        $agentLeft = @(Get-AgentProcesses | Where-Object { $_.ProcessName -like 'python*' }).Count -gt 0
        $dnsLeft = @(Get-LoopbackDnsAdapters)
    } while (($agentLeft -or $dnsLeft.Count -gt 0) -and (Get-Date) -lt $deadline)
    Add-Result 'Agent đã tắt hẳn' (-not $agentLeft)
    Add-Result 'DNS Windows đã trở về như cũ' ($dnsLeft.Count -eq 0) ($dnsLeft -join ', ')
    $online = Test-SystemDns
    Add-Result 'Có mạng sau khi đóng agent' $online
    if ($agentLeft -or $dnsLeft.Count -gt 0 -or -not $online) {
        Show-Diagnostics
        Write-Host 'Đang tắt agent và trả DNS về để máy có mạng lại...' -ForegroundColor Yellow
        Reset-Agent
        Write-Host "Có mạng sau khi script tự khôi phục: $(Test-SystemDns)"
    }
}

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'Hãy mở PowerShell bằng "Run as administrator" rồi chạy lại.' -ForegroundColor Red
    exit 1
}
$LogPath = Join-Path $Root ("a3_ket_qua_{0}.txt" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
[void](Start-Transcript -LiteralPath $LogPath)
try {
    try {
        Invoke-A3Test
    } catch {
        Add-Result 'Script chạy trọn vẹn' $false "$_ (dòng $($_.InvocationInfo.ScriptLineNumber))"
    }
    $failed = @($Results | Where-Object { -not $_.Ok })
    Write-Host "`n=== TỔNG KẾT ===" -ForegroundColor Cyan
    foreach ($r in $Results) { Write-Host ("  {0}  {1}" -f $(if ($r.Ok) { 'ĐẠT ' } else { 'HỎNG' }), $r.Name) }
    if ($failed.Count -eq 0) {
        Write-Host 'A3 (phần mất mạng): ĐẠT' -ForegroundColor Green
    } else {
        Write-Host "A3: KHÔNG ĐẠT ($($failed.Count) mục hỏng)" -ForegroundColor Red
    }
} finally {
    [void](Stop-Transcript)
    Write-Host "Kết quả đã lưu: $LogPath"
}
exit $(if ($failed.Count -eq 0) { 0 } else { 1 })
