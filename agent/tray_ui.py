"""Giao diện khay hệ thống & màn hình minh bạch cho trẻ (NT1, NT3, NT4, NT5)."""
import argparse
import ctypes
import datetime as dt
import ntpath
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from urllib.parse import urlparse
import httpx

from .config import DEFAULT_DATA_DIR, LOCAL_IPC_PORT
from .local_store import LocalStore
from .screen_time import windows_idle_seconds, windows_session_locked
from .tray_icon import TrayIcon
from .win_lock import (
    KeyboardLockBlocker,
    get_virtual_screen_rect,
    is_window_on_current_desktop,
    pin_window_all_virtual_desktops,
)

_SUBJ_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def normalize_domain_input(raw: str) -> str:
    """Bóc tách hostname sạch từ chuỗi người dùng nhập (hỗ trợ cả URL đầy đủ như https://tiktok.com/abc)."""
    s = (raw or "").strip()
    if not s:
        return ""
    if "://" in s:
        host = urlparse(s).hostname or ""
    else:
        host = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].split(":", 1)[0]
    host = host.strip().strip(".").lower()
    if not host or "." not in host or not _SUBJ_RE.match(host):
        return ""
    return host


def normalize_exe_input(raw: str) -> str:
    """Bóc tách tên file thực thi sạch từ tên hoặc đường dẫn (ví dụ C:\\Games\\valorant.exe -> valorant.exe)."""
    s = (raw or "").strip().strip('"').strip("'")
    if not s:
        return ""
    base = ntpath.basename(s.replace("/", "\\"))
    base = os.path.basename(base).strip()
    if not base or len(base) > 60 or not _SUBJ_RE.match(base):
        return ""
    return base


def resolve_ipc_token(ipc_token: str = "", data_dir: str | Path = DEFAULT_DATA_DIR) -> str:
    """Lấy khóa IPC theo thứ tự: tham số truyền vào -> biến môi trường -> agent.db cục bộ."""
    if ipc_token:
        return ipc_token
    if env_tok := os.getenv("OGK_IPC_TOKEN", "").strip():
        return env_tok
    db_path = Path(data_dir) / "agent.db"
    if db_path.exists() and os.access(db_path, os.W_OK):
        try:
            store = LocalStore(db_path)
        except sqlite3.OperationalError:   # tài khoản trẻ không có quyền trên agent.db (ACL)
            store = None
        if store:
            try:
                return store.get_kv("ipc_token")
            finally:
                store.close()
    try:
        return (Path(data_dir) / "ipc.token").read_text(encoding="ascii").strip()
    except OSError:
        return ""


def format_alert_message(alert: dict) -> str:
    kind = alert.get("kind", "")
    subj = alert.get("subject", "")
    detail = alert.get("detail", "")
    ts = alert.get("ts", "")
    prefix = f"[{ts}] " if ts else ""
    if kind == "quota_warning":
        return f"{prefix}Sắp hết thời gian dùng máy hôm nay (mốc {subj})."
    if kind == "time_reduced":
        return f"{prefix}Phụ huynh đã giảm {subj} thời gian dùng máy hôm nay."
    if kind == "locked":
        if subj == "parent_lock":
            return f"{prefix}Phụ huynh đã tạm khóa máy từ xa."
        if subj == "schedule":
            return f"{prefix}Hiện đang ngoài khung giờ được phép dùng máy theo lịch tuần."
        return f"{prefix}Đã hết thời gian dùng máy hôm nay. Em có thể bấm «Xin thêm giờ»."
    if kind == "blocked_domain":
        reason = f" ({detail})" if detail else ""
        return f"{prefix}Trang {subj} vừa bị chặn{reason}."
    if kind == "blocked_app":
        reason = f" ({detail})" if detail else ""
        return f"{prefix}Ứng dụng {subj} vừa bị chặn{reason}."
    if kind == "clock_anomaly":
        return f"{prefix}Phát hiện giờ hệ thống thay đổi bất thường."
    if kind == "eye_rest":
        return f"{prefix}Em đã nhìn màn hình 20 phút. Hãy nhìn ra xa khoảng 6 mét trong 20 giây cho mắt nghỉ nhé!"
    if kind == "paused":
        return f"{prefix}Bố mẹ đang cho tạm nghỉ: luật tạm dừng và không ghi nhận gì cho tới khi hết giờ nghỉ."
    if kind == "resumed":
        return f"{prefix}Hết giờ tạm nghỉ, luật được áp dụng trở lại."
    if kind == "policy_rejected":
        return f"{prefix}Luật lưu trên máy đã bị sửa nên không được dùng. Máy đang chờ tải lại luật đúng từ máy chủ."
    return f"{prefix}{kind}: {subj}"


def explain_block_reason(kind: str, detail: str, owner_note: str = "Do phụ huynh đặt") -> str:
    """Giải thích dễ hiểu cho học sinh lý do bị chặn và ai đặt luật (NT4)."""
    d = (detail or "").strip()
    reason_map = {
        "not_allowed": "Máy đang ở chế độ chỉ cho phép ứng dụng trong danh sách, và ứng dụng này chưa có trong đó.",
        "disabled": "Ứng dụng này hiện đang bị tắt trong danh sách quản lý.",
        "schedule_closed": "Hiện đang ngoài khung giờ được phép dùng máy theo lịch tuần.",
        "daily_limit": "Em đã dùng hết thời gian cho phép hôm nay.",
        "group_closed": "Hiện đang ngoài khung giờ được phép của nhóm ứng dụng này.",
        "group_limit": "Em đã dùng hết số phút cho phép của nhóm này hôm nay.",
        "parent_block": "Trang web này nằm trong danh sách chặn thủ công.",
        "doh_endpoint": "Đây là máy chủ DNS mã hóa (DoH) bị chặn để giữ bộ lọc web hoạt động.",
        "device_locked": "Máy tính hiện đang bị khóa nên chỉ mở được các trang học tập/khẩn cấp.",
        "social": "Nhóm Mạng xã hội đang được đặt ở chế độ chặn.",
        "games": "Nhóm Trò chơi đang được đặt ở chế độ chặn.",
        "entertainment": "Nhóm Giải trí đang được đặt ở chế độ chặn.",
        "inappropriate": "Trang web thuộc nhóm nội dung không phù hợp lứa tuổi.",
    }
    if d in reason_map:
        desc = reason_map[d]
    elif d.endswith("_limit"):
        desc = "Đã hết thời gian hoặc ngoài khung giờ Giải trí nên trang thuộc nhóm hạn chế tạm bị chặn."
    elif kind == "blocked_app":
        desc = "Ứng dụng này hiện chưa được phép mở theo luật đang áp dụng."
    else:
        desc = "Trang web này hiện chưa được phép truy cập theo luật đang áp dụng."
    owner = (owner_note or "Do phụ huynh đặt").strip()
    return f"{desc}\nNgười đặt luật: {owner}"


def format_requests_text(items: list[dict], offline: bool = False) -> str:
    if offline:
        return "Không tải được danh sách yêu cầu vì máy đang ngoại tuyến."
    if not items:
        return "Em chưa gửi yêu cầu nào. Có thể bấm «Xin thêm giờ», «Xin mở ứng dụng» hoặc «Trang bị chặn nhầm?»."
    status_map = {"approved": "ĐÃ DUYỆT", "pending": "ĐANG CHỜ", "denied": "CHƯA DUYỆT"}
    lines = []
    for it in items:
        st = status_map.get(it.get("status", ""), str(it.get("status", "")).upper())
        ts = _local_time(it.get("created_at"))
        kind = it.get("kind", "")
        if kind == "more_time":
            label = f"Xin thêm {it.get('minutes', 0)} phút"
        elif kind == "unlock":
            label = "Xin mở khóa máy"
        elif kind == "unblock_domain":
            label = f"Xin mở trang {it.get('subject', '')}"
        else:
            label = f"Xin mở ứng dụng {it.get('subject', '')}"
        reason = f" — “{it.get('reason')}”" if it.get("reason") else ""
        lines.append(f"[{st}] {label} ({ts}){reason}")
    return "\n".join(lines)


def format_lock_screen_copy(lock_reason: str, used_min: int, daily_limit_min: int) -> tuple[str, str]:
    if lock_reason == "parent":
        return (
            "MÁY ĐANG TẠM KHÓA",
            "Phụ huynh đã tạm khóa máy tính từ xa.\nMàn hình sẽ tự mở khi phụ huynh bấm «Mở khóa» hoặc duyệt yêu cầu «Xin mở khóa» của em.",
        )
    if lock_reason == "schedule":
        return (
            "NGOÀI KHUNG GIỜ CHO PHÉP",
            "Hiện đang ngoài khung giờ được phép dùng máy theo lịch tuần.\nEm có thể bấm «Xin mở khóa». Nếu bố mẹ đồng ý, máy mở đến hết khung 30 phút hiện tại.",
        )
    return (
        "ĐÃ HẾT THỜI GIAN HÔM NAY",
        f"Em đã dùng {used_min} / {daily_limit_min} phút cho phép hôm nay.\nEm có thể bấm «Xin thêm giờ» để gửi lời nhắn cho bố mẹ.",
    )


GROUP_STYLE = {   # nhóm -> (tên hiển thị, màu, hình vẽ)
    "study": ("Học tập", "#0f766e", "book"), "fun": ("Giải trí", "#d97706", "play"),
    "game": ("Trò chơi", "#7c3aed", "pad"), "other": ("Khác", "#64748b", "box"),
}


def report_picture(rep: dict) -> dict:
    """Số liệu cho hình minh họa «Hôm nay em đã dùng gì»: khuôn mặt, câu nói đơn giản và cột từng nhóm."""
    used, lim = max(0, int(rep.get("used_today") or 0)), max(0, int(rep.get("daily_limit_min") or 0))
    pct = min(100, round(used * 100 / lim)) if lim else 0
    if not lim:
        mood, text = "happy", f"Hôm nay em đã dùng máy {used} phút."
    elif used >= lim:
        mood, text = "sleepy", f"Em đã dùng hết {lim} phút hôm nay. Mình nghỉ thôi nào!"
    elif pct >= 80:
        mood, text = "calm", f"Em đã dùng {used} phút. Sắp hết giờ rồi, còn {lim - used} phút."
    else:
        mood, text = "happy", f"Em đã dùng {used} phút. Em còn {lim - used} phút."
    mins = {g: max(0, int(v or 0)) for g, v in (rep.get("group_today") or {}).items()}
    top = max([*mins.values(), 1])
    bars = [
        {"label": lab, "color": col, "icon": ico, "min": mins.get(g, 0), "frac": mins.get(g, 0) / top}
        for g, (lab, col, ico) in GROUP_STYLE.items() if g != "other" or mins.get(g)
    ]
    return {"mood": mood, "text": text, "pct": pct, "bars": bars}


def draw_report_picture(cv: tk.Canvas, rep: dict):
    """Vẽ bằng hình cơ bản của Tk nên không phụ thuộc phông biểu tượng trên máy của trẻ."""
    pic = report_picture(rep)
    cv.delete("all")
    ring = {"happy": "#0f766e", "calm": "#d97706", "sleepy": "#b91c1c"}[pic["mood"]]
    # Vòng tròn: phần thời gian đã dùng; khuôn mặt ở giữa
    cv.create_oval(16, 16, 124, 124, outline="#dbe4e1", width=12)
    if pic["pct"] >= 100:
        cv.create_oval(16, 16, 124, 124, outline=ring, width=12)
    elif pic["pct"] > 0:
        cv.create_arc(16, 16, 124, 124, start=90, extent=-3.6 * pic["pct"], style="arc", outline=ring, width=12)
    cv.create_oval(36, 36, 104, 104, fill="#fde68a", outline="")
    for x in (57, 83):
        if pic["mood"] == "sleepy":
            cv.create_line(x - 6, 63, x + 6, 63, width=3, fill="#1f2937")
        else:
            cv.create_oval(x - 4, 57, x + 4, 67, fill="#1f2937", outline="")
    if pic["mood"] == "happy":
        cv.create_arc(52, 60, 88, 92, start=200, extent=140, style="arc", width=3, outline="#1f2937")
    else:
        cv.create_line(60, 84, 80, 84, width=3, fill="#1f2937")
    cv.create_text(144, 8, anchor="nw", width=360, text=pic["text"], font=("Segoe UI", 11, "bold"), fill="#1f2937")
    for i, b in enumerate(pic["bars"]):
        y = 50 + i * 24
        _draw_group_icon(cv, b["icon"], 144, y, b["color"])
        cv.create_text(170, y + 8, anchor="w", text=b["label"], font=("Segoe UI", 9), fill="#1f2937")
        cv.create_rectangle(235, y + 2, 425, y + 15, fill="#eef3f1", outline="")
        if b["min"]:
            cv.create_rectangle(235, y + 2, 235 + max(4, int(190 * b["frac"])), y + 15, fill=b["color"], outline="")
        cv.create_text(433, y + 8, anchor="w", text=f"{b['min']} phút", font=("Segoe UI", 9, "bold"), fill="#1f2937")


def _draw_group_icon(cv: tk.Canvas, icon: str, x: int, y: int, color: str):
    if icon == "book":
        cv.create_polygon(x, y + 2, x + 8, y + 4, x + 8, y + 16, x, y + 14, fill=color)
        cv.create_polygon(x + 18, y + 2, x + 10, y + 4, x + 10, y + 16, x + 18, y + 14, fill=color)
    elif icon == "play":
        cv.create_oval(x, y, x + 17, y + 17, fill=color, outline="")
        cv.create_polygon(x + 6, y + 4, x + 6, y + 13, x + 14, y + 8.5, fill="white")
    elif icon == "pad":
        cv.create_oval(x, y + 3, x + 18, y + 15, fill=color, outline="")
        cv.create_line(x + 3, y + 9, x + 8, y + 9, fill="white", width=2)
        cv.create_line(x + 5.5, y + 6, x + 5.5, y + 12, fill="white", width=2)
        cv.create_oval(x + 11, y + 7, x + 15, y + 11, fill="white", outline="")
    else:
        cv.create_rectangle(x + 1, y + 2, x + 16, y + 15, fill=color, outline="")


def format_report_text(rep: dict) -> str:
    lines = []
    if rep.get("offline"):
        lines.append("(Đang ngoại tuyến — hiển thị số liệu cục bộ)")
    used = rep.get("used_today", 0)
    lim = rep.get("daily_limit_min", 0)
    lines.append(f"Hôm nay đã dùng: {used} phút / {lim} phút")
    lines.append(f"Số lần bị chặn (7 ngày): {rep.get('blocked_apps', 0)} app · {rep.get('blocked_domains', 0)} trang web")
    lines.append("")
    lines.append("Top ứng dụng (7 ngày qua):")
    top_apps = rep.get("top") or []
    if top_apps:
        for item in top_apps:
            lines.append(f"  • {item.get('name', '?')} ({item.get('group', 'khác')}): {item.get('min', 0)} phút")
    else:
        lines.append("  (Chưa có dữ liệu)")
    lines.append("")
    lines.append("Top tên miền (7 ngày qua):")
    top_doms = rep.get("top_domains") or []
    if top_doms:
        for dm in top_doms:
            lines.append(f"  • {dm.get('domain', '?')}: {dm.get('count', 0)} lượt")
    else:
        lines.append("  (Chưa có dữ liệu)")
    return "\n".join(lines)


def _local_time(ts) -> str:
    """Máy chủ gửi giờ UTC, trẻ cần thấy giờ trên máy mình."""
    try:
        return dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(ts or "")[:16].replace("T", " ")


def format_audit_text(items: list[dict], offline: bool = False) -> str:
    if offline:
        return "Không tải được nhật ký thay đổi luật vì máy đang ngoại tuyến."
    if not items:
        return "Chưa có nhật ký thay đổi luật nào."
    lines = []
    for it in items:
        ts = _local_time(it.get("ts"))
        action = it.get("label") or it.get("action", "")
        changed = ", ".join(it.get("changed") or [])
        suffix = f" ({changed})" if changed else ""
        lines.append(f"[{ts}] {action}{suffix}")
    return "\n".join(lines)


class TrayApp:
    def __init__(
        self,
        ipc_port: int = LOCAL_IPC_PORT,
        ipc_token: str = "",
        data_dir: str | Path = DEFAULT_DATA_DIR,
        require_icon: bool = sys.platform == "win32",
    ):
        self.base = f"http://127.0.0.1:{ipc_port}"
        self.data_dir = Path(data_dir)
        self._explicit_token = ipc_token
        self.headers: dict[str, str] = {}
        self._last_alert_id = 0
        self._last_blocked: dict | None = None
        self._lock_win: tk.Toplevel | None = None
        self._lock_maintain_job: str | None = None
        self._lock_respawned = False
        self._lock_form: tk.Frame | None = None
        self._lock_revoked = False
        self._lock_reason = ""
        self._dialog_open = False
        self._time_warning: tk.Toplevel | None = None
        self._eye_win: tk.Toplevel | None = None
        self._kbd_blocker = KeyboardLockBlocker()
        self._block_popup: tk.Toplevel | None = None
        self._block_popup_cooldown: dict[tuple[str, str], float] = {}
        self._owner_note = "Do phụ huynh đặt"
        self._refresh_headers()

        self.icon = TrayIcon()
        self.require_icon = require_icon
        self.icon_failed = False

        self.root = tk.Tk()
        self.root.title("Người Bạn Đồng Hành — Máy của em")
        self.root.geometry("560x540")
        self.status_var = tk.StringVar(value="Đang kết nối với dịch vụ...")
        self.info_var = tk.StringVar(value="")
        self.alert_var = tk.StringVar(value="Người Bạn Đồng Hành đã khởi động — hiển thị minh bạch cho em.")
        self.dns_warn_var = tk.StringVar(value="")
        self._quota_pct_var = tk.DoubleVar(value=0.0)
        self._quota_bar_label_var = tk.StringVar(value="")
        self._lock_title_var = tk.StringVar(value="")
        self._lock_desc_var = tk.StringVar(value="")
        self._lock_usage_var = tk.StringVar(value="")
        self._lock_minutes_var = tk.StringVar(value="15")
        self._lock_reason_var = tk.StringVar(value="")
        self._lock_msg_var = tk.StringVar(value="")
        self._lock_code_var = tk.StringVar(value="")

        tk.Label(self.root, text="Người Bạn Đồng Hành", font=("Segoe UI", 14, "bold")).pack(pady=(10, 2))
        tk.Label(self.root, textvariable=self.status_var, fg="#0f766e", font=("Segoe UI", 11, "bold")).pack(pady=2)

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=8)

        # Tab 1: Tổng quan & Đối thoại (NT1, NT3)
        tab_home = tk.Frame(self.tabs)
        self.tabs.add(tab_home, text="Tổng quan")

        tk.Label(
            tab_home,
            text=(
                "Ứng dụng này ghi nhận gì về em:\n"
                "• Tên ứng dụng em dùng và tổng số phút.\n"
                "• Tên miền cấp hai (ví dụ youtube.com).\n"
                "Không chụp màn hình, không đọc tin nhắn, không lưu URL đầy đủ."
            ),
            justify="left",
            bg="#eef3f1",
            padx=10,
            pady=8,
        ).pack(fill="x", padx=10, pady=8)

        tk.Label(tab_home, textvariable=self.info_var, justify="left", wraplength=490).pack(pady=4, padx=10)

        self.dns_warn_frame = tk.Frame(tab_home, bg="#fee2e2", padx=8, pady=6)
        tk.Label(
            self.dns_warn_frame,
            textvariable=self.dns_warn_var,
            bg="#fee2e2",
            fg="#991b1b",
            justify="left",
            wraplength=330,
        ).pack(side="left", fill="x", expand=True)
        tk.Button(
            self.dns_warn_frame,
            text="Bật chặn web (Admin)",
            command=self.request_admin_web_filter,
            bg="#b91c1c",
            fg="white",
            padx=8,
        ).pack(side="right", padx=(6, 0))

        self.auth_warn_frame = tk.Frame(tab_home, bg="#fee2e2", padx=8, pady=6)
        tk.Label(
            self.auth_warn_frame,
            text="Thiết bị đã bị thu hồi hoặc mất hiệu lực ghép đôi. Vui lòng ghép đôi lại bằng mã 8 ký tự mới.",
            bg="#fee2e2",
            fg="#991b1b",
            justify="left",
            wraplength=330,
        ).pack(side="left", fill="x", expand=True)
        tk.Button(
            self.auth_warn_frame,
            text="Ghép đôi lại",
            command=self.re_enroll_device,
            bg="#b91c1c",
            fg="white",
            padx=8,
        ).pack(side="right", padx=(6, 0))

        self.alert_frame = tk.Frame(tab_home, bg="#fef3c7", padx=8, pady=6)
        self.alert_label = tk.Label(
            self.alert_frame, textvariable=self.alert_var, bg="#fef3c7", fg="#92400e", justify="left", wraplength=360
        )
        self.alert_label.pack(side="left", fill="x", expand=True)
        self.quick_btn = tk.Button(
            self.alert_frame, text="Xin mở ngay", command=self.ask_quick_unblock, bg="#b45309", fg="white", padx=8
        )

        btn_frame = tk.Frame(tab_home)
        btn_frame.pack(pady=10)
        tk.Button(
            btn_frame, text="Xin thêm giờ", command=self.ask_more_time, bg="#0f766e", fg="white", padx=10
        ).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Xin mở ứng dụng", command=self.ask_open_app, padx=10).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Trang bị chặn nhầm?", command=self.ask_unblock, padx=10).pack(side="left", padx=5)

        # Tab 2: Hôm nay em đã dùng gì (F3, NT5)
        tab_report = tk.Frame(self.tabs)
        self.tabs.add(tab_report, text="Hôm nay em đã dùng gì")
        bar_box = tk.Frame(tab_report)
        bar_box.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(bar_box, textvariable=self._quota_bar_label_var, anchor="w", font=("Segoe UI", 9, "bold")).pack(fill="x")
        ttk.Progressbar(bar_box, variable=self._quota_pct_var, maximum=100.0).pack(fill="x", pady=(2, 0))
        tk.Button(tab_report, text="Làm mới báo cáo", command=self.refresh_report, padx=8).pack(anchor="e", padx=10, pady=4)
        self.report_canvas = tk.Canvas(tab_report, height=150, highlightthickness=0, bg="white")
        self.report_canvas.pack(fill="x", padx=10, pady=(0, 6))
        self.report_text = tk.Text(tab_report, wrap="word", state="disabled", font=("Segoe UI", 9))
        self.report_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # Tab 3: Nhật ký thay đổi luật (NT5)
        tab_audit = tk.Frame(self.tabs)
        self.tabs.add(tab_audit, text="Nhật ký luật")
        tk.Button(tab_audit, text="Làm mới nhật ký", command=self.refresh_audit, padx=8).pack(anchor="e", padx=10, pady=6)
        self.audit_text = tk.Text(tab_audit, wrap="word", state="disabled", font=("Segoe UI", 9))
        self.audit_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # Tab 4: Yêu cầu của em (NT3)
        tab_reqs = tk.Frame(self.tabs)
        self.tabs.add(tab_reqs, text="Yêu cầu của em")
        tk.Button(tab_reqs, text="Làm mới yêu cầu", command=self.refresh_requests, padx=8).pack(anchor="e", padx=10, pady=6)
        self.requests_text = tk.Text(tab_reqs, wrap="word", state="disabled", font=("Segoe UI", 9))
        self.requests_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self.tabs.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self.alert_frame.pack(fill="x", padx=10, pady=6)
        if self.icon.start():
            self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw)   # đóng cửa sổ thì vẫn còn biểu tượng khay
        elif self.require_icon:
            self.icon_failed = True   # không có chế độ ẩn: thiếu biểu tượng thì không chạy tiếp (F5)
            print(f"[OGK] Không hiển thị được biểu tượng khay: {self.icon.error}", file=sys.stderr)
            self.root.after(0, self.root.destroy)
            return
        self.root.after(100, self._poll)

    def _show_window(self):
        self.root.deiconify()
        self.root.lift()

    def _handle_icon_actions(self):
        while not self.icon.actions.empty():
            action = self.icon.actions.get()
            self._show_window()
            if action == "more_time":
                self.root.after(0, self.ask_more_time)   # hộp thoại mở ngoài _poll để không làm dừng nhịp báo hiện diện

    def _report_presence(self):
        """Báo cho agent biết biểu tượng còn hiển thị và em có đang thao tác hay không (đo trong đúng phiên của em)."""
        self._ipc_post("/tray", {
            "icon_visible": self.icon.visible or not self.require_icon,
            "idle_sec": windows_idle_seconds(),
            "session_locked": windows_session_locked(),
        })

    def _set_text(self, widget: tk.Text, content: str):
        widget.config(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.config(state="disabled")

    def _on_tab_changed(self, _event=None):
        idx = self.tabs.index(self.tabs.select())
        if idx == 1:
            self.refresh_report()
        elif idx == 2:
            self.refresh_audit()
        elif idx == 3:
            self.refresh_requests()

    def _refresh_headers(self):
        tok = resolve_ipc_token(self._explicit_token, self.data_dir)
        self.headers = {"X-IPC-Token": tok} if tok else {}

    def _ipc_get(self, path: str) -> httpx.Response:
        if not self.headers.get("X-IPC-Token"):
            self._refresh_headers()
        with httpx.Client(trust_env=False, timeout=2.0) as cli:
            r = cli.get(f"{self.base}{path}", headers=self.headers)
            if r.status_code == 403 and not self._explicit_token:
                self._refresh_headers()
                r = cli.get(f"{self.base}{path}", headers=self.headers)
        return r

    def _ipc_post(self, path: str, payload: dict, timeout: float = 5.0) -> httpx.Response:
        if not self.headers.get("X-IPC-Token"):
            self._refresh_headers()
        with httpx.Client(trust_env=False, timeout=timeout) as cli:
            r = cli.post(f"{self.base}{path}", headers=self.headers, json=payload)
            if r.status_code == 403 and not self._explicit_token:
                self._refresh_headers()
                r = cli.post(f"{self.base}{path}", headers=self.headers, json=payload)
        if r.status_code >= 400:
            try:
                err = r.json().get("error")
            except Exception:
                err = ""
            raise RuntimeError(err or f"Không gửi được yêu cầu (mã HTTP {r.status_code}).")
        return r

    def _show_block_popup(self, alert: dict):
        """Popup nổi giải thích rõ lý do chặn + người đặt luật + nút Xin mở ngay (NT4)."""
        kind = alert.get("kind", "")
        subj = alert.get("subject", "")
        detail = alert.get("detail", "")
        if not subj or self._lock_win is not None:
            return
        now_m = time.monotonic()
        key = (kind, subj)
        if now_m - self._block_popup_cooldown.get(key, -100.0) < 30.0:
            return
        self._block_popup_cooldown[key] = now_m
        self._last_blocked = alert

        if self._block_popup is not None:
            try:
                if self._block_popup.winfo_exists():
                    self._block_popup.destroy()
            except Exception:
                pass

        pop = tk.Toplevel(self.root)
        pop.title("Giải thích lý do chặn")
        pop.configure(bg="#fef3c7")
        pop.attributes("-topmost", True)
        pop.resizable(False, False)
        sw = pop.winfo_screenwidth()
        sh = pop.winfo_screenheight()
        pop.geometry(f"390x195+{max(10, sw - 410)}+{max(10, sh - 255)}")

        title_txt = f"Ứng dụng «{subj}» vừa bị chặn" if kind == "blocked_app" else f"Trang «{subj}» vừa bị chặn"
        tk.Label(pop, text=title_txt, bg="#fef3c7", fg="#92400e", font=("Segoe UI", 10, "bold"), wraplength=360).pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        tk.Label(
            pop,
            text=explain_block_reason(kind, detail, self._owner_note),
            bg="#fef3c7",
            fg="#78350f",
            justify="left",
            wraplength=360,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=12, pady=(0, 10))

        btn_row = tk.Frame(pop, bg="#fef3c7")
        btn_row.pack(fill="x", padx=12, pady=(0, 10))

        def _req_open():
            try:
                pop.destroy()
            except Exception:
                pass
            self.ask_quick_unblock()

        tk.Button(btn_row, text="Xin mở ngay", command=_req_open, bg="#b45309", fg="white", padx=10).pack(side="left")
        tk.Button(btn_row, text="Đã hiểu", command=pop.destroy, padx=10).pack(side="right")

        self._block_popup = pop
        pop.after(10000, lambda: pop.destroy() if pop.winfo_exists() else None)

    def _show_time_warning(self, text: str):
        """Cửa sổ nhắc giờ không chặn vòng lặp giao diện: hết giờ thì vẫn khóa dù em chưa bấm «Đã hiểu»."""
        self._close_time_warning()
        win = tk.Toplevel(self.root)
        win.title("Thông báo thời gian")
        win.attributes("-topmost", True)
        win.resizable(False, False)
        tk.Label(win, text=text, wraplength=360, justify="left", font=("Segoe UI", 11), padx=16, pady=14).pack()
        tk.Button(win, text="Đã hiểu", command=win.destroy, padx=14).pack(pady=(0, 12))
        win.geometry(f"+{max(10, win.winfo_screenwidth() // 2 - 200)}+80")
        self._time_warning = win

    def _show_eye_rest(self, seconds: int = 20):
        """Nhắc nghỉ mắt 20-20-20: đếm ngược rồi tự đóng, em bỏ qua được và máy không bị khóa."""
        if self._eye_win is not None and self._eye_win.winfo_exists():
            return
        win = tk.Toplevel(self.root)
        win.title("Nghỉ mắt một chút")
        win.attributes("-topmost", True)
        win.resizable(False, False)
        face = tk.Canvas(win, width=120, height=64, highlightthickness=0)
        for x in (12, 68):
            face.create_oval(x, 14, x + 40, 50, fill="white", outline="#0f766e", width=3)
            face.create_oval(x + 13, 23, x + 29, 39, fill="#0f766e", outline="")
        face.pack(pady=(12, 0))
        tk.Label(win, text=format_alert_message({"kind": "eye_rest"}), wraplength=340, font=("Segoe UI", 11), padx=16).pack(pady=8)
        left = tk.Label(win, font=("Segoe UI", 20, "bold"), fg="#0f766e")
        left.pack()
        tk.Button(win, text="Bỏ qua", command=win.destroy, padx=14).pack(pady=(6, 12))
        win.geometry(f"+{max(10, win.winfo_screenwidth() // 2 - 190)}+80")
        self._eye_win = win

        def countdown(n: int):
            if not win.winfo_exists():
                return
            if n <= 0:
                win.destroy()
                return
            left.config(text=f"{n} giây")
            win.after(1000, countdown, n - 1)

        countdown(seconds)

    def _close_eye_rest(self):
        if self._eye_win is not None and self._eye_win.winfo_exists():
            self._eye_win.destroy()
        self._eye_win = None

    def _close_time_warning(self):
        if self._time_warning is not None and self._time_warning.winfo_exists():
            self._time_warning.destroy()
        self._time_warning = None

    def _handle_alerts(self, alerts: list[dict]):
        new_alerts = [a for a in alerts if int(a.get("id", 0)) > self._last_alert_id]
        if not new_alerts:
            return
        self._last_alert_id = max(int(a.get("id", 0)) for a in new_alerts)
        latest = new_alerts[-1]
        self.alert_var.set(format_alert_message(latest))
        self.alert_frame.pack(fill="x", padx=10, pady=6)
        if latest.get("kind") in ("blocked_domain", "blocked_app") and latest.get("subject"):
            self._last_blocked = latest
            self.quick_btn.pack(side="right", padx=(6, 0))
        else:
            self._last_blocked = None
            self.quick_btn.pack_forget()
        for a in new_alerts:
            if a.get("kind") == "quota_warning":
                self._show_time_warning(format_alert_message(a))
            elif a.get("kind") == "eye_rest":
                self._show_eye_rest()
            elif a.get("kind") in ("blocked_app", "blocked_domain"):
                self._show_block_popup(a)

    def _maintain_lock_window(self):
        if self._lock_win is None or not self._lock_win.winfo_exists():
            self._lock_maintain_job = None
            return
        if not self._dialog_open:
            try:
                if sys.platform == "win32":
                    hwnd = self._lock_hwnd()
                    on_current = is_window_on_current_desktop(hwnd)
                    if not on_current and not self._lock_respawned:
                        # Nếu bé vuốt touchpad chuyển Virtual Desktop -> tạo lại trên desktop hiện tại.
                        # Chỉ một lần cho mỗi lần chuyển: tạo lại liên tục thì em không kịp bấm nút.
                        self._lock_respawned = True
                        form_open = self._lock_form is not None and bool(self._lock_form.winfo_manager())
                        self._lock_win.destroy()
                        self._lock_win = None
                        self._lock_maintain_job = None
                        self._create_lock_window()
                        if form_open:
                            self._open_lock_form()
                        return
                    if on_current:
                        self._lock_respawned = False
                    pin_window_all_virtual_desktops(hwnd)
                self._lock_win.lift()
                self._lock_win.attributes("-topmost", True)
            except Exception:
                pass
        self._lock_maintain_job = self.root.after(250, self._maintain_lock_window)

    def _lock_hwnd(self) -> int:
        """HWND của khung ngoài cùng; winfo_id() chỉ là cửa sổ con bên trong, đổi owner/topmost trên đó sẽ sai."""
        return int(self._lock_win.wm_frame(), 16)

    def _create_lock_window(self):
        win = tk.Toplevel(self.root)
        win.title("Người Bạn Đồng Hành — Màn hình khóa")
        win.configure(bg="#0f172a")
        vrect = get_virtual_screen_rect()
        if sys.platform == "win32" and vrect is not None:
            vx, vy, vw, vh = vrect
            win.overrideredirect(True)
            win.geometry(f"{vw}x{vh}+{vx}+{vy}")
        else:
            win.attributes("-fullscreen", True)
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", lambda: None)
        win.bind("<Alt-F4>", lambda _e: "break")
        win.bind("<Escape>", lambda _e: "break")

        box = tk.Frame(win, bg="#0f172a")
        box.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(
            box, textvariable=self._lock_title_var, fg="#f8fafc", bg="#0f172a",
            font=("Segoe UI", 26, "bold"),
        ).pack(pady=(0, 14))
        tk.Label(
            box, textvariable=self._lock_desc_var, fg="#cbd5e1", bg="#0f172a",
            font=("Segoe UI", 13), justify="center",
        ).pack(pady=(0, 12))
        tk.Label(
            box, textvariable=self._lock_usage_var, fg="#5eead4", bg="#0f172a",
            font=("Segoe UI", 12, "bold"),
        ).pack(pady=(0, 24))
        self._lock_ask_btn = tk.Button(
            box, text="Xin thêm giờ / Gửi lời nhắn cho bố mẹ", command=self.ask_more_time,
            bg="#0f766e", fg="white", font=("Segoe UI", 12, "bold"), padx=18, pady=10,
        )
        self._lock_pair_form = self._build_lock_pair_form(box)
        self._lock_msg_label = tk.Label(
            box, textvariable=self._lock_msg_var, fg="#fde68a", bg="#0f172a",
            font=("Segoe UI", 12), wraplength=600, justify="center",
        )
        self._lock_msg_label.pack(pady=(14, 0))
        self._lock_form = self._build_lock_form(box)
        self._layout_lock_actions()

        self._lock_win = win
        win.update_idletasks()
        if sys.platform == "win32":
            pin_window_all_virtual_desktops(self._lock_hwnd())
        win.lift()
        (self._lock_code_entry if self._lock_revoked else win).focus_force()
        if self._lock_maintain_job is not None:
            try:
                self.root.after_cancel(self._lock_maintain_job)
            except Exception:
                pass
        self._lock_maintain_job = self.root.after(250, self._maintain_lock_window)

    def _build_lock_form(self, box: tk.Frame) -> tk.Frame:
        """Ô xin thêm giờ nằm ngay trên màn hình khóa: hộp thoại riêng có thể bị màn hình khóa che mất."""
        form = tk.Frame(box, bg="#0f172a")
        label = {"fg": "#cbd5e1", "bg": "#0f172a", "font": ("Segoe UI", 12)}
        self._lock_minutes_label = tk.Label(form, text="Số phút (5–120):", **label)
        self._lock_minutes_label.grid(row=0, column=0, sticky="e", padx=(0, 8), pady=6)
        self._lock_minutes_entry = tk.Entry(form, textvariable=self._lock_minutes_var, width=6, font=("Segoe UI", 12))
        self._lock_minutes_entry.grid(row=0, column=1, sticky="w")
        tk.Label(form, text="Lý do gửi bố mẹ:", **label).grid(row=1, column=0, sticky="e", padx=(0, 8), pady=6)
        self._lock_reason_entry = tk.Entry(form, textvariable=self._lock_reason_var, width=40, font=("Segoe UI", 12))
        self._lock_reason_entry.grid(row=1, column=1, sticky="w")
        self._lock_send_btn = tk.Button(
            form, text="Gửi", command=self._submit_lock_request,
            bg="#0f766e", fg="white", font=("Segoe UI", 12, "bold"), padx=18, pady=4,
        )
        self._lock_send_btn.grid(row=2, column=1, sticky="w", pady=(8, 0))
        for entry in (self._lock_minutes_entry, self._lock_reason_entry):
            entry.bind("<Return>", lambda _e: self._submit_lock_request())
        return form

    def _build_lock_pair_form(self, box: tk.Frame) -> tk.Frame:
        """Thiết bị đã bị thu hồi: phụ huynh không mở khóa từ xa được nữa nên phải ghép đôi lại ngay tại đây."""
        form = tk.Frame(box, bg="#0f172a")
        tk.Label(
            form, fg="#cbd5e1", bg="#0f172a", font=("Segoe UI", 12), wraplength=600, justify="center",
            text=(
                "Máy này không còn ghép đôi với tài khoản của bố mẹ.\n"
                "Nhờ bố mẹ tạo mã ghép đôi mới ở mục «Hồ sơ & Độ tuổi» rồi nhập vào đây.\n"
                "Khi ghép đôi lại, ứng dụng tiếp tục ghi nhận tên ứng dụng, số phút dùng và tên miền như trước."
            ),
        ).pack(pady=(0, 12))
        row = tk.Frame(form, bg="#0f172a")
        row.pack()
        self._lock_code_entry = tk.Entry(
            row, textvariable=self._lock_code_var, width=12, font=("Consolas", 18), justify="center"
        )
        self._lock_code_entry.pack(side="left", padx=(0, 10))
        self._lock_code_entry.bind("<Return>", lambda _e: self._submit_lock_pair())
        self._lock_pair_btn = tk.Button(
            row, text="Đồng ý & Ghép đôi lại", command=self._submit_lock_pair,
            bg="#0f766e", fg="white", font=("Segoe UI", 12, "bold"), padx=18, pady=6,
        )
        self._lock_pair_btn.pack(side="left")
        return form

    def _layout_lock_actions(self):
        """Đã bị thu hồi thì xin thêm giờ không tới được bố mẹ: thay bằng ô nhập mã ghép đôi."""
        shown, hidden = self._lock_ask_btn, self._lock_pair_form
        if self._lock_revoked:
            shown, hidden = hidden, shown
            self._lock_form.pack_forget()
        hidden.pack_forget()
        shown.pack(before=self._lock_msg_label)
        ask_unlock = self._asks_unlock()
        self._lock_ask_btn.config(text=f"Xin {'mở khóa' if ask_unlock else 'thêm giờ'} / Gửi lời nhắn cho bố mẹ")
        for w in (self._lock_minutes_label, self._lock_minutes_entry):
            w.grid_remove() if ask_unlock else w.grid()

    def _asks_unlock(self) -> bool:
        """Thêm giờ chỉ mở được máy khóa do hết giờ; phụ huynh khóa hoặc ngoài khung giờ thì phải xin mở khóa."""
        return self._lock_reason in ("parent", "schedule")

    def _submit_lock_pair(self):
        code = self._lock_code_var.get().strip().upper()
        if len(code) != 8:
            self._lock_msg_var.set("Mã ghép đôi gồm 8 ký tự.")
            return
        self._lock_msg_var.set("Đang ghép đôi...")
        self.root.update_idletasks()
        try:
            self._ipc_post("/re-enroll", {"code": code}, timeout=20.0)
        except Exception as e:
            self._lock_msg_var.set(f"Chưa ghép đôi được: {e}")
            return
        self._lock_code_var.set("")
        self._lock_msg_var.set("Đã ghép đôi lại. Máy sẽ mở khóa nếu đang trong khung giờ cho phép.")

    def _open_lock_form(self):
        if self._lock_revoked:
            self._lock_code_entry.focus_force()
            return
        self._lock_msg_var.set("")
        self._lock_form.pack(pady=(14, 0))
        self._lock_reason_entry.focus_force()

    def _submit_lock_request(self):
        ask_unlock = self._asks_unlock()
        try:
            mins = int(self._lock_minutes_var.get().strip())
        except ValueError:
            mins = 0
        reason = self._lock_reason_var.get().strip()
        if not ask_unlock and not 5 <= mins <= 120:
            self._lock_msg_var.set("Số phút phải từ 5 đến 120.")
            return
        if not reason:
            self._lock_msg_var.set("Em hãy viết lý do để bố mẹ hiểu nhé.")
            return
        payload = (
            {"kind": "unlock", "subject": self._lock_reason, "reason": reason} if ask_unlock
            else {"kind": "more_time", "minutes": mins, "reason": reason}
        )
        try:
            self._ipc_post("/request", payload)
        except Exception as e:
            self._lock_msg_var.set(f"Chưa gửi được: {e}")
            return
        self._lock_reason_var.set("")
        self._lock_form.pack_forget()
        self._lock_msg_var.set("Đã gửi yêu cầu. Khi bố mẹ duyệt, máy sẽ tự mở khóa.")

    def _close_open_dialog(self):
        """Hộp thoại đang mở lúc máy khóa vẫn giữ grab: nó nằm khuất phía sau và nuốt mọi cú bấm trên màn hình khóa."""
        try:
            grabbed = self.root.grab_current()
            if grabbed is not None and grabbed.winfo_toplevel() is not self.root:
                grabbed.winfo_toplevel().destroy()
        except (KeyError, tk.TclError):
            pass

    def _show_lock_screen(self, lock_reason: str, used: int, lim: int, revoked: bool = False):
        headline, detail = format_lock_screen_copy(lock_reason, used, lim)
        self._lock_title_var.set(headline)
        self._lock_desc_var.set(detail)
        self._lock_usage_var.set(f"Hôm nay: {used} / {lim} phút")
        self._kbd_blocker.start()
        self._close_time_warning()
        self._close_eye_rest()

        newly_revoked = revoked and not self._lock_revoked
        changed = (revoked, lock_reason) != (self._lock_revoked, self._lock_reason)
        self._lock_revoked, self._lock_reason = revoked, lock_reason
        if self._lock_win is not None and self._lock_win.winfo_exists():
            if changed:
                self._layout_lock_actions()
                if newly_revoked:
                    self._lock_msg_var.set("")
                    self._lock_code_entry.focus_force()
            if not self._dialog_open:
                self._lock_win.lift()
                self._lock_win.attributes("-topmost", True)
            return

        self._close_open_dialog()
        self._lock_msg_var.set("")
        self._lock_respawned = False
        self._create_lock_window()

    def _hide_lock_screen(self):
        if self._lock_maintain_job is not None:
            try:
                self.root.after_cancel(self._lock_maintain_job)
            except Exception:
                pass
            self._lock_maintain_job = None
        self._kbd_blocker.stop()
        if self._lock_win is not None:
            try:
                if self._lock_win.winfo_exists():
                    self._lock_win.destroy()
            except Exception:
                pass
            self._lock_win = None

    def _poll(self):
        self._handle_icon_actions()
        try:
            r = self._ipc_get("/status")
            if r.status_code == 200:
                self._report_presence()
                d = r.json()
                used_sec = int(d.get("used_sec", int(d.get("used_min", 0)) * 60))
                used = used_sec // 60
                sec_rem = used_sec % 60
                lim = int(d.get("daily_limit_min", 0))
                self._owner_note = str(d.get("owner_note") or "Do phụ huynh đặt")
                if lim > 0:
                    self._quota_pct_var.set(min(100.0, (used / lim) * 100.0))
                    self._quota_bar_label_var.set(f"Hôm nay em đã dùng {used} / {lim} phút")
                else:
                    self._quota_pct_var.set(0.0)
                    self._quota_bar_label_var.set(f"Hôm nay em đã dùng {used} phút")
                locked = bool(d.get("locked", False))
                lock_reason = d.get("lock_reason") or ("parent" if locked else "")
                auth_revoked = bool(d.get("auth_revoked", False))
                if auth_revoked:
                    self.status_var.set("THIẾT BỊ ĐÃ BỊ THU HỒI — CẦN GHÉP ĐÔI LẠI")
                    if not self.auth_warn_frame.winfo_ismapped():
                        self.auth_warn_frame.pack(fill="x", padx=10, pady=(2, 4))
                else:
                    if self.auth_warn_frame.winfo_ismapped():
                        self.auth_warn_frame.pack_forget()
                    pause_min = -(-int(d.get("pause_left_sec", 0)) // 60)
                    self.status_var.set(
                        "ĐANG KHÓA MÁY" if locked
                        else f"Bố mẹ đang cho tạm nghỉ, còn {pause_min} phút" if pause_min
                        else f"Hôm nay: {used}p {sec_rem:02d}s / {lim} phút"
                    )
                dns_sys = d.get("dns_system_active", False)
                dns_line = (
                    "Lọc web trình duyệt: Đang bật (DNS 127.0.0.1:53)"
                    if dns_sys
                    else f"Lọc web trình duyệt: Chưa gắn DNS hệ thống (cổng test {d.get('dns_port', '?')} — cần quyền Administrator)"
                )
                self.info_var.set(
                    f"Phiên bản luật: v{d.get('policy_version', 0)} · Hàng đợi sự kiện: {d.get('queued', 0)}\n{dns_line}"
                )
                if sys.platform == "win32" and not dns_sys:
                    err_txt = str(d.get("dns_error") or "").strip()
                    warn_msg = (
                        f"Chặn web chưa hoạt động: {err_txt}"
                        if err_txt
                        else "Chặn web chưa bật trên Windows (cần quyền Administrator để mở DNS cổng 53)."
                    )
                    self.dns_warn_var.set(warn_msg)
                    if not self.dns_warn_frame.winfo_ismapped():
                        self.dns_warn_frame.pack(fill="x", padx=10, pady=(2, 4))
                else:
                    if self.dns_warn_frame.winfo_ismapped():
                        self.dns_warn_frame.pack_forget()
                left = f"còn {max(0, lim - used)} phút" if lim > 0 else f"đã dùng {used} phút"
                self.icon.update("Người Bạn Đồng Hành · " + ("máy đang khóa" if locked else left), locked)
                self._handle_alerts(d.get("alerts") or [])
                if locked:
                    self._show_lock_screen(lock_reason, used, lim, auth_revoked)
                else:
                    self._hide_lock_screen()
            elif r.status_code == 403:
                self.status_var.set("Chưa xác thực được khóa IPC cục bộ")
        except Exception:
            self.status_var.set("Không kết nối được tới Service cục bộ")
        self.root.after(1000, self._poll)

    def refresh_report(self):
        try:
            r = self._ipc_get("/report")
            if r.status_code == 200:
                rep = r.json()
                draw_report_picture(self.report_canvas, rep)
                self._set_text(self.report_text, format_report_text(rep))
            else:
                self._set_text(self.report_text, f"Không tải được báo cáo (mã {r.status_code}).")
        except Exception as e:
            self._set_text(self.report_text, f"Lỗi kết nối Service cục bộ: {e}")

    def refresh_audit(self):
        try:
            r = self._ipc_get("/audit")
            if r.status_code == 200:
                d = r.json()
                self._set_text(self.audit_text, format_audit_text(d.get("items") or [], offline=bool(d.get("offline"))))
            else:
                self._set_text(self.audit_text, f"Không tải được nhật ký (mã {r.status_code}).")
        except Exception as e:
            self._set_text(self.audit_text, f"Lỗi kết nối Service cục bộ: {e}")

    def refresh_requests(self):
        try:
            r = self._ipc_get("/requests")
            if r.status_code == 200:
                d = r.json()
                self._set_text(self.requests_text, format_requests_text(d.get("items") or [], offline=bool(d.get("offline"))))
            else:
                self._set_text(self.requests_text, f"Không tải được danh sách yêu cầu (mã {r.status_code}).")
        except Exception as e:
            self._set_text(self.requests_text, f"Lỗi kết nối Service cục bộ: {e}")

    def request_admin_web_filter(self):
        if sys.platform != "win32":
            messagebox.showinfo("Không hỗ trợ", "Chức năng nâng quyền UAC chỉ áp dụng trên Windows.")
            return
        params = f'-m agent.start --elevate --data-dir "{self.data_dir.resolve()}"'
        try:
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, str(Path.cwd()), 1)
        except Exception as e:
            messagebox.showerror("Lỗi", f"Không thể yêu cầu quyền Administrator: {e}")
            return
        if rc > 32:
            self.root.after(500, self.root.destroy)
        else:
            messagebox.showwarning("Đã hủy", "Bạn chưa cấp quyền Administrator nên chặn web chưa được bật.")

    def re_enroll_device(self):
        try:
            subprocess.Popen(
                [sys.executable, "-m", "agent.start", "--re-enroll", "--data-dir", str(self.data_dir.resolve())],
                cwd=str(Path.cwd()),
            )
            self.root.after(300, self.root.destroy)
        except Exception as e:
            messagebox.showerror("Lỗi", f"Không mở được màn hình ghép đôi lại: {e}")

    def ask_quick_unblock(self):
        if not self._last_blocked:
            return
        kind = "unblock_domain" if self._last_blocked["kind"] == "blocked_domain" else "open_app"
        raw_subj = self._last_blocked.get("subject", "")
        subj = normalize_domain_input(raw_subj) if kind == "unblock_domain" else normalize_exe_input(raw_subj)
        if not subj:
            return
        reason = simpledialog.askstring("Lý do", f"Vì sao em muốn mở {subj}?")
        if not reason:
            return
        try:
            self._ipc_post("/request", {"kind": kind, "subject": subj, "reason": reason})
            messagebox.showinfo("Đã gửi", f"Đã gửi yêu cầu mở {subj} tới phụ huynh.")
        except Exception as e:
            messagebox.showerror("Không gửi được", str(e))

    def ask_more_time(self):
        if self._lock_win is not None and self._lock_win.winfo_exists():
            self._open_lock_form()
            return
        self._dialog_open = True
        parent = self.root
        try:
            mins = simpledialog.askinteger(
                "Xin thêm giờ", "Em muốn xin thêm bao nhiêu phút?",
                initialvalue=15, minvalue=5, maxvalue=120, parent=parent,
            )
            if not mins:
                return
            reason = simpledialog.askstring("Lý do", "Lý do gửi bố mẹ:", parent=parent)
            if not reason:
                return
            try:
                self._ipc_post("/request", {"kind": "more_time", "minutes": mins, "reason": reason})
                messagebox.showinfo("Đã gửi", "Yêu cầu xin thêm giờ đã được gửi tới phụ huynh.", parent=parent)
            except Exception as e:
                messagebox.showerror("Lỗi", str(e), parent=parent)
        finally:
            self._dialog_open = False
            if self._lock_win is not None and self._lock_win.winfo_exists():
                self._lock_win.attributes("-topmost", True)
                self._lock_win.lift()

    def ask_open_app(self):
        exe_raw = simpledialog.askstring("Xin mở ứng dụng", "Nhập tên file ứng dụng (ví dụ: puzzle.exe):")
        if not exe_raw:
            return
        exe = normalize_exe_input(exe_raw)
        if not exe:
            messagebox.showwarning("Tên file chưa đúng", "Chỉ nhập tên file thực thi không dấu cách (ví dụ: puzzle.exe).")
            return
        reason = simpledialog.askstring("Lý do", "Vì sao em muốn mở ứng dụng này?")
        if not reason:
            return
        try:
            self._ipc_post("/request", {"kind": "open_app", "subject": exe, "reason": reason})
            messagebox.showinfo("Đã gửi", f"Yêu cầu xin mở {exe} đã được gửi tới phụ huynh.")
        except Exception as e:
            messagebox.showerror("Không gửi được", str(e))

    def ask_unblock(self):
        dom_raw = simpledialog.askstring("Báo chặn nhầm", "Nhập tên miền hoặc dán địa chỉ trang bị chặn (ví dụ: school.edu.vn):")
        if not dom_raw:
            return
        dom = normalize_domain_input(dom_raw)
        if not dom:
            messagebox.showwarning("Tên miền chưa đúng", "Vui lòng nhập tên miền hợp lệ (ví dụ: school.edu.vn hoặc tiktok.com).")
            return
        reason = simpledialog.askstring("Lý do", "Vì sao em cần mở trang này?")
        if not reason:
            return
        try:
            self._ipc_post("/request", {"kind": "unblock_domain", "subject": dom, "reason": reason})
            messagebox.showinfo("Đã gửi", f"Đã gửi yêu cầu mở trang {dom} tới phụ huynh.")
        except Exception as e:
            messagebox.showerror("Không gửi được", str(e))

    def run(self):
        try:
            self.root.mainloop()
        finally:
            self._kbd_blocker.stop()
            self.icon.stop()


def main():
    p = argparse.ArgumentParser(description="Giao diện minh bạch cho trẻ — Người Bạn Đồng Hành")
    p.add_argument("--ipc-port", type=int, default=LOCAL_IPC_PORT)
    p.add_argument("--ipc-token", default="")
    p.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    args = p.parse_args()
    TrayApp(ipc_port=args.ipc_port, ipc_token=args.ipc_token, data_dir=args.data_dir).run()


if __name__ == "__main__":
    main()
