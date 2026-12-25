"""Mở giao diện của trẻ trong phiên đăng nhập đang hoạt động từ Windows Service (phiên 0)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_NO_SESSION = 0xFFFFFFFF


def tray_command(data_dir: Path) -> str:
    return subprocess.list2cmdline(
        [sys.executable, "-m", "agent.start", "--tray-only", "--no-elevate", "--data-dir", str(data_dir)]
    )


def launch_tray_in_active_session(data_dir: Path) -> int | str:
    """Trả về PID của giao diện vừa mở, 'no_session' (chưa ai đăng nhập) hoặc 'error'."""
    if sys.platform != "win32":
        return "error"
    import pywintypes
    import win32con
    import win32process
    import win32profile
    import win32ts

    sid = win32ts.WTSGetActiveConsoleSessionId()
    if sid == _NO_SESSION:
        return "no_session"
    try:
        token = win32ts.WTSQueryUserToken(sid)
    except pywintypes.error:
        return "no_session"   # màn hình đăng nhập: phiên có nhưng chưa có người dùng
    try:
        si = win32process.STARTUPINFO()
        si.lpDesktop = "winsta0\\default"
        env = win32profile.CreateEnvironmentBlock(token, False)
        flags = win32con.CREATE_NO_WINDOW | win32con.CREATE_UNICODE_ENVIRONMENT
        _hproc, _hthread, pid, _tid = win32process.CreateProcessAsUser(
            token, None, tray_command(data_dir), None, None, False, flags, env, str(ROOT), si
        )
        return pid
    except pywintypes.error as e:
        print(f"[OGK] Không mở được giao diện trong phiên {sid}: {e}")
        return "error"
    finally:
        token.Close()
