"""Hỗ trợ khóa màn hình xuyên Virtual Desktop, đa màn hình và chặn phím tắt chuyển desktop trên Windows 10/11."""
import atexit
import ctypes
from ctypes import wintypes
import sys
import threading
from typing import Callable
import uuid

VK_TAB = 0x09
VK_ESCAPE = 0x1B
VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_F4 = 0x73

LLKHF_ALTDOWN = 0x20
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012

GWL_EXSTYLE = -20
GWLP_HWNDPARENT = -8
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
SWP_NOACTIVATE = 0x0010

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

_CLSID_VDM = "{AA509086-5CA9-4C25-8F95-589D3C07B48A}"
_IID_VDM = "{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}"


def should_block_key_event(vk_code: int, flags: int, ctrl_down: bool = False) -> bool:
    """Trả True nếu phím/tổ hợp phím cần chặn khi đang khóa máy (cho phép gõ chữ/số bình thường để xin giờ)."""
    if vk_code in (VK_LWIN, VK_RWIN):
        return True
    if (flags & LLKHF_ALTDOWN) and vk_code in (VK_TAB, VK_ESCAPE, VK_F4):
        return True
    if ctrl_down and vk_code == VK_ESCAPE:
        return True
    return False


def get_virtual_screen_rect(
    platform: str | None = None,
    metrics_fn: Callable[[int], int] | None = None,
) -> tuple[int, int, int, int] | None:
    """Trả về (x, y, width, height) phủ toàn bộ các màn hình kết nối trên Windows."""
    if (platform or sys.platform) != "win32":
        return None
    try:
        gm = metrics_fn or ctypes.windll.user32.GetSystemMetrics
        vx = int(gm(SM_XVIRTUALSCREEN))
        vy = int(gm(SM_YVIRTUALSCREEN))
        vw = int(gm(SM_CXVIRTUALSCREEN))
        vh = int(gm(SM_CYVIRTUALSCREEN))
        if vw > 0 and vh > 0:
            return (vx, vy, vw, vh)
    except Exception:
        pass
    return None


def pin_window_all_virtual_desktops(
    hwnd: int,
    platform: str | None = None,
    user32=None,
) -> bool:
    """Gỡ Owner và gắn WS_EX_TOOLWINDOW|WS_EX_TOPMOST để cửa sổ hiển thị xuyên mọi Virtual Desktop Windows 10/11."""
    if (platform or sys.platform) != "win32" or not hwnd or int(hwnd) <= 0:
        return False
    try:
        u32 = user32 if user32 is not None else ctypes.windll.user32
        get_long = getattr(u32, "GetWindowLongPtrW", None) or getattr(u32, "GetWindowLongW")
        set_long = getattr(u32, "SetWindowLongPtrW", None) or getattr(u32, "SetWindowLongW")
        if user32 is None:
            get_long.argtypes = [wintypes.HWND, ctypes.c_int]
            get_long.restype = ctypes.c_ssize_t
            set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            set_long.restype = ctypes.c_ssize_t
            u32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint,
            ]
            u32.SetWindowPos.restype = wintypes.BOOL

        # Gỡ quan hệ owner để Windows không ép cửa sổ khóa nằm kẹt ở Virtual Desktop của cửa sổ gốc
        set_long(hwnd, GWLP_HWNDPARENT, 0)
        exstyle = int(get_long(hwnd, GWL_EXSTYLE))
        new_exstyle = (exstyle | WS_EX_TOOLWINDOW | WS_EX_TOPMOST) & ~WS_EX_APPWINDOW
        set_long(hwnd, GWL_EXSTYLE, new_exstyle)
        u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW | SWP_NOACTIVATE)
        return True
    except Exception:
        return False


def _guid_bytes(guid_str: str) -> ctypes.Array:
    raw = uuid.UUID(guid_str).bytes_le
    return (ctypes.c_ubyte * 16).from_buffer_copy(raw)


_vdm_tls = threading.local()


def _get_vdm_ptr():
    ptr = getattr(_vdm_tls, "ptr", None)
    if ptr is not None:
        return ptr
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoCreateInstance.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long
    ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
    clsid = _guid_bytes(_CLSID_VDM)
    iid = _guid_bytes(_IID_VDM)
    out = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(out))
    if hr != 0 or not out.value:
        return None
    _vdm_tls.ptr = out
    return out


def is_window_on_current_desktop(hwnd: int, platform: str | None = None) -> bool:
    """Kiểm tra qua COM IVirtualDesktopManager xem cửa sổ khóa có nằm trên Virtual Desktop hiện tại không."""
    if (platform or sys.platform) != "win32" or not hwnd or int(hwnd) <= 0:
        return True
    try:
        vdm = _get_vdm_ptr()
        if not vdm:
            return True
        vtbl = ctypes.cast(vdm, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn_type = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.POINTER(wintypes.BOOL))
        fn = fn_type(vtbl[3])  # slot 3: IsWindowOnCurrentVirtualDesktop
        on_cur = wintypes.BOOL(True)
        hr = fn(vdm, wintypes.HWND(hwnd), ctypes.byref(on_cur))
        if hr != 0:
            return True
        return bool(on_cur.value)
    except Exception:
        return True


class KeyboardLockBlocker:
    """Hook bàn phím mức thấp (WH_KEYBOARD_LL) tạm chặn phím chuyển desktop/cửa sổ khi đang khóa máy."""

    def __init__(self, platform: str | None = None):
        self._platform = platform or sys.platform
        self._lock = threading.Lock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._hook_handle = None
        self._hook_proc_ref = None
        if self._platform == "win32":
            atexit.register(self.stop)

    @property
    def active(self) -> bool:
        return self._running

    def start(self) -> bool:
        if self._platform != "win32":
            return False
        with self._lock:
            if self._running:
                return True
            self._running = True
            self._ready.clear()
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()
        self._ready.wait(timeout=1.0)
        return self._running

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._running = False
            tid = self._thread_id
            thread = self._thread
            self._thread = None
            self._thread_id = 0
        if self._platform == "win32" and tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        if thread and thread.is_alive():
            thread.join(timeout=1.5)

    def _run_loop(self):
        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())

        lresult_t = ctypes.c_ssize_t
        hook_cb_t = ctypes.WINFUNCTYPE(lresult_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = lresult_t
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_cb_t, ctypes.c_void_p, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = ctypes.c_void_p
        user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL

        def _hook_proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code >= 0 and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                ctrl_down = bool(
                    (user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
                    or (user32.GetAsyncKeyState(VK_LCONTROL) & 0x8000)
                    or (user32.GetAsyncKeyState(VK_RCONTROL) & 0x8000)
                )
                if should_block_key_event(int(kb.vkCode), int(kb.flags), ctrl_down=ctrl_down):
                    return 1
            return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

        self._hook_proc_ref = hook_cb_t(_hook_proc)
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc_ref, None, 0)
        self._hook_handle = hook
        self._ready.set()
        if not hook:
            with self._lock:
                self._running = False
            self._hook_proc_ref = None
            return

        msg = wintypes.MSG()
        try:
            while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            try:
                user32.UnhookWindowsHookEx(hook)
            except Exception:
                pass
            self._hook_handle = None
            self._hook_proc_ref = None
