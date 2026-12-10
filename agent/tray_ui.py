"""Giao diện khay hệ thống & màn hình minh bạch cho trẻ (NT1, NT3, NT4, NT5)."""
import argparse
import os
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, simpledialog
import httpx

from .config import DEFAULT_DATA_DIR, LOCAL_IPC_PORT
from .local_store import LocalStore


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
        self._refresh_headers()

        self.root = tk.Tk()
        self.root.title("Người Bạn Đồng Hành — Máy của em")
        self.root.geometry("480x440")
        self.status_var = tk.StringVar(value="Đang kết nối với dịch vụ...")
        self.info_var = tk.StringVar(value="")

        tk.Label(self.root, text="Người Bạn Đồng Hành", font=("Segoe UI", 14, "bold")).pack(pady=(12, 2))
        tk.Label(self.root, textvariable=self.status_var, fg="#0f766e", font=("Segoe UI", 11, "bold")).pack(pady=4)
        tk.Label(
            self.root,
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
        ).pack(fill="x", padx=14, pady=8)

        tk.Label(self.root, textvariable=self.info_var, justify="left", wraplength=440).pack(pady=6, padx=14)

        btn_frame = tk.Frame(self.root)
        btn_frame.pack(pady=10)
        tk.Button(
            btn_frame, text="Xin thêm giờ", command=self.ask_more_time, bg="#0f766e", fg="white", padx=10
        ).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Xin mở ứng dụng", command=self.ask_open_app, padx=10).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Trang bị chặn nhầm?", command=self.ask_unblock, padx=10).pack(side="left", padx=5)
        self._poll()

    def _refresh_headers(self):
        tok = resolve_ipc_token(self._explicit_token, self.data_dir)
        self.headers = {"X-IPC-Token": tok} if tok else {}

    def _ipc_get(self, path: str) -> httpx.Response:
        if not self.headers.get("X-IPC-Token"):
            self._refresh_headers()
        r = httpx.get(f"{self.base}{path}", headers=self.headers, timeout=1.5)
        if r.status_code == 403 and not self._explicit_token:
            self._refresh_headers()
            r = httpx.get(f"{self.base}{path}", headers=self.headers, timeout=1.5)
        return r

    def _ipc_post(self, path: str, payload: dict) -> httpx.Response:
        if not self.headers.get("X-IPC-Token"):
            self._refresh_headers()
        r = httpx.post(f"{self.base}{path}", headers=self.headers, json=payload, timeout=3.0)
        if r.status_code == 403 and not self._explicit_token:
            self._refresh_headers()
            r = httpx.post(f"{self.base}{path}", headers=self.headers, json=payload, timeout=3.0)
        r.raise_for_status()
        return r

    def _poll(self):
        try:
            r = self._ipc_get("/status")
            if r.status_code == 200:
                d = r.json()
                used = d.get("used_min", 0)
                lim = d.get("daily_limit_min", 0)
                locked = d.get("locked", False)
                self.status_var.set("ĐANG KHÓA MÁY" if locked else f"Hôm nay: {used} / {lim} phút")
                self.info_var.set(
                    f"Phiên bản luật: v{d.get('policy_version', 0)} · Hàng đợi sự kiện: {d.get('queued', 0)}"
                )
            elif r.status_code == 403:
                self.status_var.set("Chưa xác thực được khóa IPC cục bộ")
        except Exception:
            self.status_var.set("Không kết nối được tới Service cục bộ")
        self.root.after(3000, self._poll)

    def ask_more_time(self):
        mins = simpledialog.askinteger(
            "Xin thêm giờ", "Em muốn xin thêm bao nhiêu phút?", initialvalue=15, minvalue=5, maxvalue=120
        )
        if not mins:
            return
        reason = simpledialog.askstring("Lý do", "Lý do gửi bố mẹ:")
        if not reason:
            return
        try:
            self._ipc_post("/request", {"kind": "more_time", "minutes": mins, "reason": reason})
            messagebox.showinfo("Đã gửi", "Yêu cầu xin thêm giờ đã được gửi tới phụ huynh.")
        except Exception as e:
            messagebox.showerror("Lỗi", str(e))

    def ask_open_app(self):
        exe = simpledialog.askstring("Xin mở ứng dụng", "Nhập tên file ứng dụng (ví dụ: puzzle.exe):")
        if not exe:
            return
        reason = simpledialog.askstring("Lý do", "Vì sao em muốn mở ứng dụng này?")
        if not reason:
            return
        try:
            self._ipc_post("/request", {"kind": "open_app", "subject": exe.strip(), "reason": reason})
            messagebox.showinfo("Đã gửi", "Yêu cầu xin mở ứng dụng đã được gửi tới phụ huynh.")
        except Exception as e:
            messagebox.showerror("Lỗi", str(e))

    def ask_unblock(self):
        dom = simpledialog.askstring("Báo chặn nhầm", "Nhập tên miền bị chặn (ví dụ: school.edu.vn):")
        if not dom:
            return
        reason = simpledialog.askstring("Lý do", "Vì sao em cần mở trang này?")
        if not reason:
            return
        try:
            self._ipc_post("/request", {"kind": "unblock_domain", "subject": dom.strip(), "reason": reason})
            messagebox.showinfo("Đã gửi", "Đã gửi phản hồi tới phụ huynh.")
        except Exception as e:
            messagebox.showerror("Lỗi", str(e))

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
