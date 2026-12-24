"""Giao diện khay hệ thống & màn hình minh bạch cho trẻ (NT1, NT3, NT4, NT5)."""
import argparse
import ntpath
import os
from pathlib import Path
import re
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from urllib.parse import urlparse
import httpx

from .config import DEFAULT_DATA_DIR, LOCAL_IPC_PORT
from .local_store import LocalStore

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
    if db_path.exists():
        store = LocalStore(db_path)
        try:
            return store.get_kv("ipc_token")
        finally:
            store.close()
    return ""


def format_alert_message(alert: dict) -> str:
    kind = alert.get("kind", "")
    subj = alert.get("subject", "")
    detail = alert.get("detail", "")
    ts = alert.get("ts", "")
    prefix = f"[{ts}] " if ts else ""
    if kind == "quota_warning":
        return f"{prefix}Sắp hết thời gian dùng máy hôm nay (mốc {subj})."
    if kind == "locked":
        if subj == "parent_lock":
            return f"{prefix}Phụ huynh đã tạm khóa máy từ xa."
        return f"{prefix}Đã hết thời gian dùng máy hôm nay. Em có thể bấm «Xin thêm giờ»."
    if kind == "blocked_domain":
        reason = f" ({detail})" if detail else ""
        return f"{prefix}Trang {subj} vừa bị chặn{reason}."
    if kind == "blocked_app":
        reason = f" ({detail})" if detail else ""
        return f"{prefix}Ứng dụng {subj} vừa bị chặn{reason}."
    if kind == "clock_anomaly":
        return f"{prefix}Phát hiện giờ hệ thống thay đổi bất thường."
    return f"{prefix}{kind}: {subj}"


def format_lock_screen_copy(lock_reason: str, used_min: int, daily_limit_min: int) -> tuple[str, str]:
    if lock_reason == "parent":
        return (
            "MÁY ĐANG TẠM KHÓA",
            "Phụ huynh đã tạm khóa máy tính từ xa.\nMàn hình sẽ tự mở lại ngay khi phụ huynh bấm «Mở khóa».",
        )
    return (
        "ĐÃ HẾT THỜI GIAN HÔM NAY",
        f"Em đã dùng {used_min} / {daily_limit_min} phút cho phép hôm nay.\nEm có thể bấm «Xin thêm giờ» để gửi lời nhắn cho bố mẹ.",
    )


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


def format_audit_text(items: list[dict], offline: bool = False) -> str:
    if offline:
        return "Không tải được nhật ký thay đổi luật vì máy đang ngoại tuyến."
    if not items:
        return "Chưa có nhật ký thay đổi luật nào."
    lines = []
    for it in items:
        ts = str(it.get("ts", ""))[:16].replace("T", " ")
        action = it.get("action", "")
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
    ):
        self.base = f"http://127.0.0.1:{ipc_port}"
        self.data_dir = Path(data_dir)
        self._explicit_token = ipc_token
        self.headers: dict[str, str] = {}
        self._last_alert_id = 0
        self._last_blocked: dict | None = None
        self._lock_win: tk.Toplevel | None = None
        self._dialog_open = False
        self._refresh_headers()

        self.root = tk.Tk()
        self.root.title("Người Bạn Đồng Hành — Máy của em")
        self.root.geometry("540x500")
        self.status_var = tk.StringVar(value="Đang kết nối với dịch vụ...")
        self.info_var = tk.StringVar(value="")
        self.alert_var = tk.StringVar(value="")
        self._lock_title_var = tk.StringVar(value="")
        self._lock_desc_var = tk.StringVar(value="")
        self._lock_usage_var = tk.StringVar(value="")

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

        # Tab 2: Báo cáo của em (NT5)
        tab_report = tk.Frame(self.tabs)
        self.tabs.add(tab_report, text="Báo cáo của em")
        tk.Button(tab_report, text="Làm mới báo cáo", command=self.refresh_report, padx=8).pack(anchor="e", padx=10, pady=6)
        self.report_text = tk.Text(tab_report, wrap="word", state="disabled", font=("Segoe UI", 9))
        self.report_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # Tab 3: Nhật ký thay đổi luật (NT5)
        tab_audit = tk.Frame(self.tabs)
        self.tabs.add(tab_audit, text="Nhật ký luật")
        tk.Button(tab_audit, text="Làm mới nhật ký", command=self.refresh_audit, padx=8).pack(anchor="e", padx=10, pady=6)
        self.audit_text = tk.Text(tab_audit, wrap="word", state="disabled", font=("Segoe UI", 9))
        self.audit_text.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self.tabs.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self._poll()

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

    def _ipc_post(self, path: str, payload: dict) -> httpx.Response:
        if not self.headers.get("X-IPC-Token"):
            self._refresh_headers()
        with httpx.Client(trust_env=False, timeout=5.0) as cli:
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
                messagebox.showwarning("Thông báo thời gian", format_alert_message(a))

    def _show_lock_screen(self, lock_reason: str, used: int, lim: int):
        headline, detail = format_lock_screen_copy(lock_reason, used, lim)
        self._lock_title_var.set(headline)
        self._lock_desc_var.set(detail)
        self._lock_usage_var.set(f"Hôm nay: {used} / {lim} phút")

        if self._lock_win is not None and self._lock_win.winfo_exists():
            if not self._dialog_open:
                self._lock_win.lift()
                self._lock_win.attributes("-topmost", True)
            return

        win = tk.Toplevel(self.root)
        win.title("Người Bạn Đồng Hành — Màn hình khóa")
        win.configure(bg="#0f172a")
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
        tk.Button(
            box, text="Xin thêm giờ / Gửi lời nhắn cho bố mẹ", command=self.ask_more_time,
            bg="#0f766e", fg="white", font=("Segoe UI", 12, "bold"), padx=18, pady=10,
        ).pack()

        win.lift()
        win.focus_force()
        self._lock_win = win

    def _hide_lock_screen(self):
        if self._lock_win is not None:
            try:
                if self._lock_win.winfo_exists():
                    self._lock_win.destroy()
            except Exception:
                pass
            self._lock_win = None

    def _poll(self):
        try:
            r = self._ipc_get("/status")
            if r.status_code == 200:
                d = r.json()
                used_sec = int(d.get("used_sec", int(d.get("used_min", 0)) * 60))
                used = used_sec // 60
                sec_rem = used_sec % 60
                lim = d.get("daily_limit_min", 0)
                locked = bool(d.get("locked", False))
                lock_reason = d.get("lock_reason") or ("parent" if locked else "")
                self.status_var.set(
                    "ĐANG KHÓA MÁY" if locked else f"Hôm nay: {used}p {sec_rem:02d}s / {lim} phút"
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
                self._handle_alerts(d.get("alerts") or [])
                if locked:
                    self._show_lock_screen(lock_reason, used, lim)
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
                self._set_text(self.report_text, format_report_text(r.json()))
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
        self._dialog_open = True
        parent = self._lock_win if (self._lock_win is not None and self._lock_win.winfo_exists()) else self.root
        if self._lock_win is not None and self._lock_win.winfo_exists():
            self._lock_win.attributes("-topmost", False)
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
        self.root.mainloop()


def main():
    p = argparse.ArgumentParser(description="Giao diện minh bạch cho trẻ — Người Bạn Đồng Hành")
    p.add_argument("--ipc-port", type=int, default=LOCAL_IPC_PORT)
    p.add_argument("--ipc-token", default="")
    p.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    args = p.parse_args()
    TrayApp(ipc_port=args.ipc_port, ipc_token=args.ipc_token, data_dir=args.data_dir).run()


if __name__ == "__main__":
    main()
