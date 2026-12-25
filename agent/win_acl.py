"""Đặt ACL cho thư mục dữ liệu: chỉ SYSTEM và Administrators được đọc/ghi, tài khoản trẻ chỉ đọc khóa IPC (F5)."""
import ctypes
import subprocess
import sys
from pathlib import Path

from .config import DEFAULT_DATA_DIR

SID_SYSTEM, SID_ADMINS, SID_USERS = "*S-1-5-18", "*S-1-5-32-544", "*S-1-5-32-545"


def acl_commands(data_dir: Path) -> list[list[str]]:
    d = str(data_dir)
    return [
        ["icacls", d, "/inheritance:r", "/grant:r", f"{SID_SYSTEM}:(OI)(CI)F", f"{SID_ADMINS}:(OI)(CI)F", f"{SID_USERS}:(RX)"],
        ["icacls", str(data_dir / "ipc.token"), "/grant:r", f"{SID_USERS}:R"],
    ]


def harden_data_dir(data_dir: Path, platform: str | None = None, is_admin: bool | None = None, run_fn=subprocess.run) -> bool:
    """Chỉ áp cho thư mục mặc định trong ProgramData khi có quyền quản trị; thư mục chạy thử giữ nguyên quyền."""
    if (platform or sys.platform) != "win32" or Path(data_dir) != DEFAULT_DATA_DIR:
        return False
    if is_admin is None:
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    if not is_admin:
        return False
    for cmd in acl_commands(Path(data_dir)):
        r = run_fn(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"[OGK] CẢNH BÁO: không đặt được ACL ({' '.join(cmd[:2])}): {r.stderr or r.stdout}", file=sys.stderr)
            return False
    return True
