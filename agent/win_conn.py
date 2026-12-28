"""Cắt các kết nối trình duyệt đã mở trước khi trang bị chặn (lọc DNS không tự ngắt được kết nối đang sống)."""
import ctypes
import socket
import sys
from typing import Callable, Iterable

import psutil

# Chỉ đụng tới trình duyệt: cắt nhầm Tailscale hay dịch vụ hệ thống có thể làm agent mất liên lạc với máy chủ
BROWSER_EXES = frozenset({
    "chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe",
    "browser.exe",   # Cốc Cốc
    "chromium.exe",
})
_DELETE_TCB = 12   # MIB_TCP_STATE_DELETE_TCB


class _MibTcpRow(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint32) for n in ("state", "local_addr", "local_port", "remote_addr", "remote_port")]


def build_tcp_row(laddr: tuple[str, int], raddr: tuple[str, int]) -> _MibTcpRow:
    """Địa chỉ và cổng nằm trong bộ nhớ theo thứ tự byte mạng, đúng như SetTcpEntry yêu cầu."""
    def addr(ip): return int.from_bytes(socket.inet_aton(ip), sys.byteorder)
    return _MibTcpRow(_DELETE_TCB, addr(laddr[0]), socket.htons(laddr[1]), addr(raddr[0]), socket.htons(raddr[1]))


def close_tcp4(laddr: tuple[str, int], raddr: tuple[str, int]) -> int:
    """Đóng một kết nối TCP IPv4. Trả về mã lỗi Windows, 0 là thành công (cần quyền Administrator)."""
    row = build_tcp_row(laddr, raddr)
    return int(ctypes.windll.iphlpapi.SetTcpEntry(ctypes.byref(row)))


def browser_connections() -> list[tuple[tuple[str, int], tuple[str, int]]]:
    """Các kết nối TCP đang mở của trình duyệt, gồm cả IPv6 (Windows không có API đóng loại này)."""
    names: dict[int, str] = {}
    out = []
    for c in psutil.net_connections(kind="tcp"):
        if not c.pid or not c.raddr or c.status not in (psutil.CONN_ESTABLISHED, psutil.CONN_SYN_SENT):
            continue
        if c.pid not in names:
            try:
                names[c.pid] = psutil.Process(c.pid).name().lower()
            except psutil.Error:
                names[c.pid] = ""
        if names[c.pid] in BROWSER_EXES:
            out.append(((c.laddr.ip, c.laddr.port), (c.raddr.ip, c.raddr.port)))
    return out


def cut_connections(
    should_cut: Callable[[str], bool],
    connections: Iterable | None = None,
    close_fn: Callable[..., int] | None = None,
) -> tuple[int, int, int]:
    """Cắt kết nối tới các IP mà should_cut trả True. Trả về (đã cắt, lỗi, IPv6 không cắt được)."""
    if connections is None:
        if sys.platform != "win32":
            return 0, 0, 0
        connections = browser_connections()
    close_fn = close_fn or close_tcp4
    cut = failed = v6 = 0
    for laddr, raddr in connections:
        if not should_cut(raddr[0]):
            continue
        if ":" in raddr[0]:
            v6 += 1
        elif close_fn(laddr, raddr) == 0:
            cut += 1
        else:
            failed += 1
    return cut, failed, v6
