"""Trình quản lý cấu hình DNS hệ thống Windows qua PowerShell script."""
import atexit
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any, Callable

DEFAULT_DNS_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "windows_dns.ps1"
DEFAULT_BACKUP_PATH = Path(os.getenv("ProgramData", "C:\\ProgramData")) / "OpenGuardKids" / "dns_backup.json"
DEFAULT_HOSTS_PATH = Path(os.getenv("SystemRoot", "C:\\Windows")) / "System32" / "drivers" / "etc" / "hosts"
_HOSTS_BEGIN = "# OGK-BEGIN"
_HOSTS_END = "# OGK-END"


class WindowsDNSManager:
    """Bật/khôi phục DNS hệ thống Windows trỏ về local DNS proxy (127.0.0.1)."""

    def __init__(
        self,
        dns_address: str = "127.0.0.1",
        script_path: str | Path | None = None,
        backup_path: str | Path | None = None,
        hosts_path: str | Path | None = None,
        runner: Callable[..., Any] | None = None,
        platform: str | None = None,
        register_atexit: bool = True,
        spawner: Callable[..., Any] | None = None,
    ):
        self.dns_address = dns_address
        self.script_path = Path(script_path) if script_path is not None else DEFAULT_DNS_SCRIPT
        self.backup_path = str(backup_path) if backup_path is not None else None
        self.hosts_path = Path(hosts_path) if hosts_path is not None else DEFAULT_HOSTS_PATH
        self._runner = runner or subprocess.run
        self._spawner = spawner or (subprocess.Popen if runner is None else None)   # runner giả: không mở tiến trình canh thật
        self._watchdog: Any = None
        self._platform = sys.platform if platform is None else platform
        self._active = False
        self._restored = False
        self._restore_lock = threading.RLock()   # handler đóng console và vòng lặp chính có thể cùng khôi phục
        self._pending_restore: Any = None   # tiến trình restore tách biệt chưa rõ kết quả
        self._register_atexit = register_atexit
        self._atexit_registered = False

        if self._register_atexit and self._is_windows():
            atexit.register(self._atexit_restore)
            self._atexit_registered = True

    def _is_windows(self) -> bool:
        return self._platform == "win32"

    def _build_command(self, action: str, enable_ipv6: bool = False) -> list[str]:
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.script_path),
            "-Action",
            action,
            "-DnsAddress",
            self.dns_address,
        ]
        if self.backup_path:
            cmd.extend(["-BackupPath", self.backup_path])
        if action in ("enable", "watch"):
            cmd.extend(["-OwnerPid", str(os.getpid())])
        if action == "enable" and enable_ipv6:
            cmd.append("-EnableIpv6")
        return cmd

    def _run_action(self, action: str, enable_ipv6: bool = False) -> Any:
        cmd = self._build_command(action, enable_ipv6=enable_ipv6)
        res = self._runner(cmd, check=False, capture_output=True, text=True, errors="replace")
        rc = getattr(res, "returncode", 0)
        if isinstance(rc, int) and rc != 0:
            stderr = getattr(res, "stderr", "") or ""
            raise RuntimeError(f"windows_dns.ps1 -Action {action} thất bại (mã thoát {rc}): {stderr.strip()}")
        return res

    def _atexit_restore(self) -> None:
        if self._active:
            try:
                self.restore()
            except Exception:
                pass
        try:
            self.clear_hosts()
        except Exception:
            pass

    def enable(self, enable_ipv6: bool = False) -> bool:
        """Trỏ DNS các adapter đang Up sang dns_address (no-op ngoài Windows)."""
        if not self._is_windows():
            return False
        self._ensure_watchdog()
        self._run_action("enable", enable_ipv6=enable_ipv6)
        self._active = True
        self._restored = False
        return True

    @staticmethod
    def _background_flags() -> int:
        """Console ẩn riêng để không chết theo cửa sổ của agent. Không kèm DETACHED_PROCESS: cờ đó làm CREATE_NO_WINDOW
        mất tác dụng, khiến powershell.exe chạy hoàn toàn không có console."""
        return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )

    def _ensure_watchdog(self) -> None:
        """Mở tiến trình canh: agent chết kiểu gì (bấm X, End task, lỗi) thì nó cũng trả DNS về."""
        if self._spawner is None or (self._watchdog is not None and self._watchdog.poll() is None):
            return
        try:
            self._watchdog = self._spawner(
                self._build_command("watch"), creationflags=self._background_flags(), close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            print(f"[DNS] Không mở được tiến trình canh DNS: {e}")

    def restore_detached(self) -> bool:
        """Khởi chạy restore DNS ở tiến trình tách biệt để không bị Windows kill dở khi đóng cửa sổ console (X)."""
        if not self._is_windows():
            return False
        with self._restore_lock:
            return self._restore_detached_locked()

    def _restore_detached_locked(self) -> bool:
        self.clear_hosts()
        if self._restored and not self._active:
            return False
        cmd = self._build_command("restore")
        try:
            self._pending_restore = subprocess.Popen(
                cmd, creationflags=self._background_flags(), close_fds=True,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception:
            return self.restore(force=True)
        try:
            rc = self._pending_restore.wait(timeout=3.5)
        except subprocess.TimeoutExpired:
            return True   # vẫn đang chạy: chưa đánh dấu đã khôi phục, restore() sẽ kiểm tra lại kết quả
        if rc == 0:
            self._mark_restored()
            return True
        self._pending_restore = None
        return self.restore(force=True)

    def _mark_restored(self) -> None:
        self._pending_restore = None
        self._active = False
        self._restored = True

    def _pending_restore_succeeded(self) -> bool:
        """Chờ tiến trình restore tách biệt (nếu có) để không chạy hai script cùng lúc; True nếu nó thành công."""
        proc, self._pending_restore = self._pending_restore, None
        if proc is None:
            return False
        try:
            return proc.wait(timeout=15) == 0
        except subprocess.TimeoutExpired:
            return False

    def restore(self, force: bool = False) -> bool:
        """Khôi phục DNS gốc/DHCP một cách idempotent (no-op ngoài Windows)."""
        if not self._is_windows():
            return False
        with self._restore_lock:
            if self._restored and not self._active and not force:
                return False
            self.clear_hosts()
            if not self._pending_restore_succeeded():
                self._run_action("restore")
            self._mark_restored()
            return True

    def status(self) -> str | None:
        """Trả về trạng thái DNS hiện tại từ script (None ngoài Windows)."""
        if not self._is_windows():
            return None
        res = self._run_action("status")
        stdout = getattr(res, "stdout", "")
        return stdout if isinstance(stdout, str) else str(stdout or "")

    def flush_cache(self) -> bool:
        """Xóa cache DNS của Windows bằng ipconfig /flushdns (no-op ngoài Windows)."""
        if not self._is_windows():
            return False
        try:
            res = self._runner(["ipconfig.exe", "/flushdns"], check=False, capture_output=True, text=True)
            return getattr(res, "returncode", 1) == 0
        except Exception:
            return False

    def get_saved_upstreams(self) -> list[tuple[str, int]]:
        """Đọc danh sách DNS IPv4 gốc từ dns_backup.json (loại bỏ loopback 127.x/::1)."""
        bpath = Path(self.backup_path) if self.backup_path else DEFAULT_BACKUP_PATH
        try:
            if not bpath.is_file():
                return []
            data = json.loads(bpath.read_text(encoding="utf-8-sig"))
        except Exception:
            return []
        adapters = data.get("adapters") if isinstance(data, dict) else None
        if isinstance(adapters, dict):
            adapters = [adapters]
        if not isinstance(adapters, list):
            return []
        seen: list[tuple[str, int]] = []
        for entry in adapters:
            if not isinstance(entry, dict):
                continue
            servers = entry.get("ServerAddresses") or []
            if isinstance(servers, str):
                servers = [servers]
            for raw_ip in servers:
                ip_str = str(raw_ip or "").strip()
                if not ip_str or ip_str == "::1":
                    continue
                try:
                    addr = ipaddress.IPv4Address(ip_str)
                except ValueError:
                    continue
                if addr.is_loopback or addr.is_unspecified:
                    continue
                item = (str(addr), 53)
                if item not in seen:
                    seen.append(item)
        return seen

    @staticmethod
    def _unfiltered_interfaces() -> set[str]:
        """GUID các card IPv4 có địa chỉ nhưng DNS chưa trỏ về proxy cục bộ (đọc Registry, không cần PowerShell)."""
        import winreg

        base = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
        out: set[str] = set()

        def _val(key, name):
            try:
                return winreg.QueryValueEx(key, name)[0]
            except OSError:
                return ""

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                guid = winreg.EnumKey(root, i)
                with winreg.OpenKey(root, guid) as k:
                    static_ips = _val(k, "IPAddress") or []
                    ips = [_val(k, "DhcpIPAddress"), *(static_ips if isinstance(static_ips, list) else [static_ips])]
                    has_ip = any(x and x != "0.0.0.0" for x in ips)
                    first_dns = str(_val(k, "NameServer") or "").replace(",", " ").split()[:1]
                    if has_ip and first_dns != ["127.0.0.1"]:
                        out.add(guid)
        return out

    def network_snapshot(self) -> tuple[frozenset, frozenset] | None:
        """(card chưa lọc, card đang Up); None khi mọi card đã được lọc hoặc không đọc được."""
        if not self._is_windows():
            return None
        try:
            import psutil

            unfiltered = frozenset(self._unfiltered_interfaces())
            up = frozenset(n for n, st in psutil.net_if_stats().items() if st.isup)
            return (unfiltered, up) if unfiltered else None
        except Exception:
            return None

    @staticmethod
    def _strip_ogk_hosts_block(text: str) -> str:
        lines = text.splitlines()
        out: list[str] = []
        skip = False
        for line in lines:
            s = line.strip()
            if s == _HOSTS_BEGIN:
                skip = True
                continue
            if s == _HOSTS_END:
                skip = False
                continue
            if not skip:
                out.append(line)
        while out and out[-1] == "":
            out.pop()
        return "\n".join(out) + ("\n" if out else "")

    def sync_hosts(self, domains: list[str] | set[str]) -> bool:
        """Đồng bộ danh sách tên miền cần chặn vào tệp hosts (tầng dự phòng chống DoH/cache trình duyệt)."""
        if not self._is_windows():
            return False
        try:
            existing = self.hosts_path.read_text(encoding="latin-1") if self.hosts_path.exists() else ""
            clean = self._strip_ogk_hosts_block(existing)
            entries: list[str] = []
            seen: set[str] = set()
            for raw in sorted({d.lower().strip(".") for d in domains if d}):
                if not raw or "." not in raw:
                    continue
                for host in (raw, f"www.{raw}" if not raw.startswith("www.") else raw):
                    if host not in seen:
                        seen.add(host)
                        entries.append(f"0.0.0.0 {host}")
                        entries.append(f":: {host}")
            if entries:
                block = "\n".join([_HOSTS_BEGIN, *entries, _HOSTS_END]) + "\n"
                new_text = (clean + "\n" + block) if clean else block
            else:
                new_text = clean
            if new_text != existing:
                self.hosts_path.write_text(new_text, encoding="latin-1")
                self.flush_cache()
            return True
        except Exception:
            return False

    def clear_hosts(self) -> bool:
        """Gỡ bỏ toàn bộ mục chặn của OGK khỏi tệp hosts."""
        if not self._is_windows():
            return False
        try:
            if not self.hosts_path.exists():
                return False
            existing = self.hosts_path.read_text(encoding="latin-1")
            if _HOSTS_BEGIN not in existing:
                return False
            clean = self._strip_ogk_hosts_block(existing)
            self.hosts_path.write_text(clean, encoding="latin-1")
            self.flush_cache()
            return True
        except Exception:
            return False

    def __enter__(self) -> "WindowsDNSManager":
        self.enable()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self.restore()
        return False
