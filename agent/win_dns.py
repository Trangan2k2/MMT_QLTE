"""Trình quản lý cấu hình DNS hệ thống Windows qua PowerShell script."""
import atexit
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable

DEFAULT_DNS_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "windows_dns.ps1"


class WindowsDNSManager:
    """Bật/khôi phục DNS hệ thống Windows trỏ về local DNS proxy (127.0.0.1)."""

    def __init__(
        self,
        dns_address: str = "127.0.0.1",
        script_path: str | Path | None = None,
        backup_path: str | Path | None = None,
        runner: Callable[..., Any] | None = None,
        platform: str | None = None,
        register_atexit: bool = True,
    ):
        self.dns_address = dns_address
        self.script_path = Path(script_path) if script_path is not None else DEFAULT_DNS_SCRIPT
        self.backup_path = str(backup_path) if backup_path is not None else None
        self._runner = runner or subprocess.run
        self._platform = sys.platform if platform is None else platform
        self._active = False
        self._restored = False
        self._register_atexit = register_atexit
        self._atexit_registered = False

        if self._register_atexit and self._is_windows():
            atexit.register(self._atexit_restore)
            self._atexit_registered = True

    def _is_windows(self) -> bool:
        return self._platform == "win32"

    def _build_command(self, action: str) -> list[str]:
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
        return cmd

    def _run_action(self, action: str) -> Any:
        cmd = self._build_command(action)
        res = self._runner(cmd, check=False, capture_output=True, text=True)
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

    def enable(self) -> bool:
        """Trỏ DNS các adapter đang Up sang dns_address (no-op ngoài Windows)."""
        if not self._is_windows():
            return False
        self._run_action("enable")
        self._active = True
        self._restored = False
        return True

    def restore(self, force: bool = False) -> bool:
        """Khôi phục DNS gốc/DHCP một cách idempotent (no-op ngoài Windows)."""
        if not self._is_windows():
            return False
        if self._restored and not self._active and not force:
            return False
        self._run_action("restore")
        self._active = False
        self._restored = True
        return True

    def status(self) -> str | None:
        """Trả về trạng thái DNS hiện tại từ script (None ngoài Windows)."""
        if not self._is_windows():
            return None
        res = self._run_action("status")
        stdout = getattr(res, "stdout", "")
        return stdout if isinstance(stdout, str) else str(stdout or "")

    def __enter__(self) -> "WindowsDNSManager":
        self.enable()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self.restore()
        return False
