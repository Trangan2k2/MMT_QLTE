"""Giao diện khay hệ thống & màn hình minh bạch cho trẻ (NT1, NT3, NT4, NT5)."""
import json
import tkinter as tk
from tkinter import messagebox, simpledialog
import httpx

from .config import LOCAL_IPC_PORT


class TrayApp:
    def __init__(self, ipc_port: int = LOCAL_IPC_PORT, ipc_token: str = ""):
        self.base = f"http://127.0.0.1:{ipc_port}"
        self.headers = {"X-IPC-Token": ipc_token} if ipc_token else {}
        self.root = tk.Tk()
        self.root.title("Người Bạn Đồng Hành — Máy của em")
        self.root.geometry("460x420")
        self.status_var = tk.StringVar(value="Đang kết nối với dịch vụ...")
        self.info_var = tk.StringVar(value="")

        tk.Label(self.root, text="Người Bạn Đồng Hành", font=("Segoe UI", 14, "bold")).pack(pady=(12, 2))
        tk.Label(self.root, textvariable=self.status_var, fg="#0f766e", font=("Segoe UI", 11)).pack(pady=4)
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

        tk.Label(self.root, textvariable=self.info_var, justify="left", wraplength=420).pack(pady=6, padx=14)

        btn_frame = tk.Frame(self.root)
        btn_frame.pack(pady=10)
        tk.Button(btn_frame, text="Xin thêm giờ", command=self.ask_more_time, bg="#0f766e", fg="white", padx=10).pack(
            side="left", padx=6
        )
        tk.Button(btn_frame, text="Trang bị chặn nhầm?", command=self.ask_unblock, padx=10).pack(side="left", padx=6)
        self._poll()

    def _poll(self):
        try:
            r = httpx.get(f"{self.base}/status", headers=self.headers, timeout=1.5)
            if r.status_code == 200:
                d = r.json()
                used = d.get("used_min", 0)
                lim = d.get("daily_limit_min", 0)
                locked = d.get("locked", False)
                self.status_var.set("ĐANG KHÓA MÁY" if locked else f"Hôm nay: {used} / {lim} phút")
                self.info_var.set(f"Phiên bản luật: v{d.get('policy_version', 0)} · Hàng đợi sự kiện: {d.get('queued', 0)}")
        except Exception:
            self.status_var.set("Không kết nối được tới Service cục bộ")
        self.root.after(3000, self._poll)

    def ask_more_time(self):
        mins = simpledialog.askinteger("Xin thêm giờ", "Em muốn xin thêm bao nhiêu phút?", initialvalue=15, minvalue=5, maxvalue=120)
        if not mins:
            return
        reason = simpledialog.askstring("Lý do", "Lý do gửi bố mẹ:")
        if not reason:
            return
        try:
            httpx.post(
                f"{self.base}/request",
                headers=self.headers,
                json={"kind": "more_time", "minutes": mins, "reason": reason},
                timeout=3.0,
            )
            messagebox.showinfo("Đã gửi", "Yêu cầu xin thêm giờ đã được gửi tới phụ huynh.")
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
            httpx.post(
                f"{self.base}/request",
                headers=self.headers,
                json={"kind": "unblock_domain", "subject": dom.strip(), "reason": reason},
                timeout=3.0,
            )
            messagebox.showinfo("Đã gửi", "Đã gửi phản hồi tới phụ huynh.")
        except Exception as e:
            messagebox.showerror("Lỗi", str(e))

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    TrayApp().run()
