"""Trình khởi chạy tự động 1 lệnh cho máy của bé (`python -m agent.start`).

Tự động:
1. Chọn thư mục dữ liệu cục bộ (không cần `export OGK_AGENT_DIR` / `$env:OGK_AGENT_DIR`).
2. Lần đầu chưa ghép đôi: mở hộp thoại GUI (hoặc CLI khi `--no-gui`/headless)
   nhập địa chỉ Server, tên máy, mã 8 ký tự và tick đồng ý (NT1).
3. Tự nhớ địa chỉ Server trong `agent.db` cho các lần mở sau.
4. Tự chọn cổng DNS trống (53 nếu có quyền Admin/root, ngược lại 15353/15354/15355
   để tránh xung đột cổng 5353 của mDNS).
5. Chống chạy trùng tiến trình: nếu dịch vụ Agent đã chạy sẵn trên cổng IPC thì chỉ mở Tray UI.
6. Tự chạy `AgentRunner` nền và mở giao diện minh bạch `TrayApp`, tự dọn dẹp khi đóng cửa sổ.
"""
import argparse
import ctypes
import os
import shutil
from pathlib import Path
import socket
import sqlite3
import sys
import threading
import time
import httpx
import psutil

from .config import DEFAULT_DATA_DIR, DEFAULT_SERVER_URL, LOCAL_IPC_PORT
from .local_store import LocalStore
from .net_client import CA_PIN_HOST_KEY, CA_PIN_NAME, AgentNetClient, current_machine_fingerprint, enroll_error_message, url_host
from .service import AgentRunner
from .tray_ui import TrayApp, resolve_ipc_token
from .win_dns import DEFAULT_BACKUP_PATH, WindowsDNSManager

FALLBACK_DNS_PORTS = (15353, 15354, 15355)


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".ogk_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def resolve_data_dir(explicit_dir: str = "") -> Path:
    """Ưu tiên: --data-dir -> OGK_AGENT_DIR -> ./agent_data (nếu đã tồn tại) -> %ProgramData%\\OpenGuardKids (Win Admin) -> ./agent_data."""
    if explicit_dir and explicit_dir.strip():
        return Path(explicit_dir.strip())
    if env_dir := os.getenv("OGK_AGENT_DIR", "").strip():
        return Path(env_dir)
    if sys.platform == "win32" and _is_writable_dir(DEFAULT_DATA_DIR):
        cwd_data = Path.cwd() / "agent_data"
        if (
            (cwd_data / "agent.db").exists()
            and is_enrolled(cwd_data, auto_clear_foreign=False)[0]
            and not (DEFAULT_DATA_DIR / "agent.db").exists()
        ):
            return cwd_data
        return DEFAULT_DATA_DIR
    if sys.platform == "win32" and os.path.exists(DEFAULT_DATA_DIR / "agent.db"):
        return DEFAULT_DATA_DIR   # đã ghép đôi và khóa quyền (win_acl): cần nâng quyền, không tạo thư mục trống mới
    return Path.cwd() / "agent_data"


def _is_admin() -> bool:
    if sys.platform == "win32":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def _can_bind_udp(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def pick_dns_port(requested_port: int | None = None) -> int:
    """Chọn cổng DNS rảnh: giữ nguyên nếu chỉ định; ưu tiên 53 khi có quyền Admin, ngược lại 15353+."""
    if requested_port is not None:
        return requested_port
    if _is_admin() and _can_bind_udp(53):
        return 53
    for port in FALLBACK_DNS_PORTS:
        if _can_bind_udp(port):
            return port
    return 0


def get_ipc_status(ipc_port: int, data_dir: Path) -> tuple[str, dict]:
    """Trả về ('running', status_dict), ('foreign', {}), hoặc ('down', {})."""
    tok = resolve_ipc_token(data_dir=data_dir)
    headers = {"X-IPC-Token": tok} if tok else {}
    try:
        with httpx.Client(trust_env=False, timeout=1.0) as cli:
            r = cli.get(f"http://127.0.0.1:{ipc_port}/status", headers=headers)
        if r.status_code == 200:
            try:
                return "running", r.json()
            except Exception:
                return "running", {}
        if r.status_code == 403:
            return "foreign", {}
        return "foreign", {}
    except httpx.RequestError:
        return "down", {}


def check_ipc_state(ipc_port: int, data_dir: Path) -> str:
    """Trả về 'running' (cùng ipc_token), 'foreign' (cổng đã có tiến trình khác token), hoặc 'down'."""
    state, _info = get_ipc_status(ipc_port, data_dir)
    return state


def is_ipc_running(ipc_port: int, data_dir: Path) -> bool:
    """Kiểm tra đã có tiến trình Agent cùng thư mục dữ liệu đang lắng nghe trên cổng IPC hay chưa."""
    return check_ipc_state(ipc_port, data_dir) == "running"


def _read_admin_token(data_dir: Path) -> str:
    """Khóa để dừng agent, chỉ quản trị viên đọc được từ agent.db."""
    db_path = data_dir / "agent.db"
    if not db_path.exists():
        return ""
    try:
        store = LocalStore(db_path)
    except sqlite3.OperationalError:
        return ""
    try:
        return store.get_kv("admin_token")
    finally:
        store.close()


def pin_server_ca(data_dir: Path, ca_file: str, server_url: str) -> Path:
    """Ghim CA cho đúng một máy chủ. Không ghi --server thì gắn với máy chủ đang ghép đôi."""
    dest = data_dir / CA_PIN_NAME
    shutil.copyfile(ca_file, dest)
    store = LocalStore(data_dir / "agent.db")
    try:
        store.set_kv(CA_PIN_HOST_KEY, url_host(server_url))
    finally:
        store.close()
    return dest


def shutdown_ipc_runner(ipc_port: int, data_dir: Path, wait_sec: float = 3.0) -> bool:
    """Gửi lệnh /shutdown qua IPC cục bộ để nhường cổng cho tiến trình Administrator mới."""
    tok = resolve_ipc_token(data_dir=data_dir)
    if not tok:
        return False
    headers = {"X-IPC-Token": tok, "X-Admin-Token": _read_admin_token(data_dir)}
    try:
        with httpx.Client(trust_env=False, timeout=2.0) as cli:
            r = cli.post(f"http://127.0.0.1:{ipc_port}/shutdown", headers=headers, json={})
        if r.status_code != 200:
            return False
    except httpx.RequestError:
        return False
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if check_ipc_state(ipc_port, data_dir) == "down":
            return True
        time.sleep(0.1)
    return check_ipc_state(ipc_port, data_dir) == "down"


def close_leftover_windows() -> int:
    """Đóng cửa sổ của bản agent cũ: agent đã dừng nhưng giao diện vẫn mở và sẽ bám vào bản mới bằng code cũ."""
    me = psutil.Process()
    keep = {me.pid} | {p.pid for p in me.parents()}   # python.exe của .venv chạy qua một tiến trình cha cùng dòng lệnh
    closed = 0
    for proc in psutil.process_iter(["name", "cmdline"]):
        cmd = proc.info["cmdline"] or []
        if proc.pid in keep or not (proc.info["name"] or "").lower().startswith("python"):
            continue
        if not any(a == "-m" and b in ("agent.start", "agent.tray_ui") for a, b in zip(cmd, cmd[1:])):
            continue
        try:
            proc.terminate()
            closed += 1
        except psutil.Error:
            pass
    return closed


def stop_previous_agent(ipc_port: int, data_dir: Path, wait_sec: float = 15.0) -> bool:
    """Dừng bản agent đang chạy (có trả lại DNS) rồi mới đóng cửa sổ cũ. False nếu bản cũ vẫn còn chạy."""
    if check_ipc_state(ipc_port, data_dir) == "running":
        shutdown_ipc_runner(ipc_port, data_dir, wait_sec=wait_sec)
    if check_ipc_state(ipc_port, data_dir) != "down":
        return False
    close_leftover_windows()
    return True


def is_enrolled(
    data_dir: Path,
    expected_machine_fp: str | None = None,
    auto_clear_foreign: bool = True,
) -> tuple[bool, str]:
    """Trả về (đã_ghép_đôi_đúng_máy, server_url_đã_lưu). Tự xóa phiên nếu agent.db bị chép từ máy khác."""
    db_path = data_dir / "agent.db"
    if not db_path.exists():
        return False, ""
    store = LocalStore(db_path)
    try:
        tok = store.get_kv("access_token")
        srv = store.get_kv("server_url")
        if not tok:
            return False, srv
        saved_mfp = store.get_kv("machine_fp")
        cur_mfp = expected_machine_fp if expected_machine_fp is not None else current_machine_fingerprint()
        if saved_mfp != cur_mfp:
            if auto_clear_foreign:
                store.clear_enrollment(keep_server_url=True)
            return False, srv
        return True, srv
    finally:
        store.close()


def verify_enrollment_online(data_dir: Path, server_url: str, client_factory=None) -> bool:
    """Xác minh token với Server trước khi chạy. Nếu bị thu hồi (401) thì xóa phiên cũ; nếu offline thì giữ nguyên."""
    db_path = data_dir / "agent.db"
    if not db_path.exists():
        return False
    store = LocalStore(db_path)
    try:
        net = client_factory(server_url, store) if client_factory else AgentNetClient(server_url, store)
        old_timeout = getattr(net.client, "timeout", None)
        try:
            net.client.timeout = 3.0
            status = net.check_session_status()
            if status == "revoked":
                store.clear_enrollment(keep_server_url=True)
                return False
            if status == "ok":   # nhớ địa chỉ mới (ví dụ chuyển từ IP LAN sang https công khai) mà không cần ghép đôi lại
                store.set_kv("server_url", server_url.strip().rstrip("/"))
        finally:
            if old_timeout is not None:
                net.client.timeout = old_timeout
        return True
    finally:
        store.close()


def enroll_device(
    data_dir: Path,
    server_url: str,
    code: str,
    device_name: str,
    agreed: bool,
    client_factory=None,
) -> tuple[bool, str]:
    """Thực hiện ghép đôi một lần (tuân thủ đồng thuận NT1). Trả về (thành_công, thông_báo)."""
    if not agreed:
        return False, "Em cần đọc giải thích và đồng ý trước khi ghép đôi (NT1)."
    clean_code = code.strip().upper()
    clean_url = server_url.strip().rstrip("/")
    if not clean_url.startswith(("http://", "https://")):
        return False, "Địa chỉ máy chủ phải bắt đầu bằng http:// hoặc https://."
    if len(clean_code) < 4:
        return False, "Vui lòng nhập mã ghép đôi 8 ký tự từ phụ huynh."

    data_dir.mkdir(parents=True, exist_ok=True)
    store = LocalStore(data_dir / "agent.db")
    try:
        net = client_factory(clean_url, store) if client_factory else AgentNetClient(clean_url, store)
        name = device_name.strip() or socket.gethostname() or "Máy của bé"
        res = net.enroll(clean_code, fingerprint=current_machine_fingerprint(), name=name)
        child_name = res.get("child_name", "")
        device_id = res.get("device_id", "")
        return True, f"Đã ghép đôi thành công với hồ sơ {child_name} (máy #{device_id})."
    except httpx.HTTPError as e:
        return False, enroll_error_message(e, clean_url)
    finally:
        store.close()


def _has_gui_display() -> bool:
    if sys.platform == "win32" or sys.platform == "darwin":
        return True
    return bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))


def prompt_enroll_cli(data_dir: Path, default_server: str) -> bool:
    print("=== Người Bạn Đồng Hành — Ghép đôi lần đầu ===")
    print("Phần mềm CHỈ ghi nhận:")
    print("  • Tên ứng dụng em mở và tổng số phút sử dụng.")
    print("  • Tên miền cấp hai (ví dụ youtube.com).")
    print("KHÔNG chụp màn hình, KHÔNG đọc tin nhắn, KHÔNG lưu URL đầy đủ.\n")
    server = input(f"Địa chỉ Server [{default_server}]: ").strip() or default_server
    dev_name = input(f"Tên máy này [{socket.gethostname()}]: ").strip() or socket.gethostname()
    code = input("Mã ghép đôi 8 ký tự: ").strip()
    agree_raw = input("Em đồng ý ghép đôi máy này? (y/N): ").strip().lower()
    ok, msg = enroll_device(data_dir, server, code, dev_name, agreed=(agree_raw in ("y", "yes", "co", "có")))
    print(msg)
    return ok


def prompt_enroll_gui(data_dir: Path, default_server: str) -> bool:
    import tkinter as tk

    result = {"ok": False}
    root = tk.Tk()
    root.title("Người Bạn Đồng Hành — Ghép đôi lần đầu")
    root.geometry("490x430")
    root.resizable(False, False)

    tk.Label(root, text="Người Bạn Đồng Hành", font=("Segoe UI", 14, "bold")).pack(pady=(12, 2))
    tk.Label(root, text="Ghép đôi máy của em (chỉ thực hiện 1 lần)", fg="#0f766e", font=("Segoe UI", 10, "bold")).pack(pady=(0, 8))

    tk.Label(
        root,
        text=(
            "Phần mềm minh bạch — CHỈ ghi nhận:\n"
            "• Tên ứng dụng em mở và tổng số phút sử dụng.\n"
            "• Tên miền cấp hai (ví dụ youtube.com).\n"
            "KHÔNG chụp màn hình, KHÔNG đọc tin nhắn, KHÔNG lưu URL đầy đủ."
        ),
        justify="left",
        bg="#eef3f1",
        padx=10,
        pady=8,
    ).pack(fill="x", padx=18, pady=(0, 10))

    form = tk.Frame(root)
    form.pack(fill="x", padx=18)

    server_var = tk.StringVar(value=default_server)
    name_var = tk.StringVar(value=socket.gethostname() or "Máy của bé")
    code_var = tk.StringVar()
    agree_var = tk.BooleanVar(value=False)
    msg_var = tk.StringVar(value="")

    tk.Label(form, text="Địa chỉ Server:", anchor="w").grid(row=0, column=0, sticky="w", pady=4)
    tk.Entry(form, textvariable=server_var, width=36).grid(row=0, column=1, sticky="we", pady=4, padx=(8, 0))

    tk.Label(form, text="Tên máy:", anchor="w").grid(row=1, column=0, sticky="w", pady=4)
    tk.Entry(form, textvariable=name_var, width=36).grid(row=1, column=1, sticky="we", pady=4, padx=(8, 0))

    tk.Label(form, text="Mã ghép đôi 8 ký tự:", anchor="w").grid(row=2, column=0, sticky="w", pady=4)
    code_entry = tk.Entry(form, textvariable=code_var, width=20, font=("Consolas", 11, "bold"))
    code_entry.grid(row=2, column=1, sticky="w", pady=4, padx=(8, 0))
    code_entry.focus_set()

    form.columnconfigure(1, weight=1)

    tk.Checkbutton(
        root,
        text="Em đã đọc rõ phần mềm ghi nhận gì và đồng ý ghép đôi máy này",
        variable=agree_var,
        wraplength=440,
        justify="left",
    ).pack(anchor="w", padx=18, pady=(10, 4))

    msg_label = tk.Label(root, textvariable=msg_var, fg="#b91c1c", wraplength=440, justify="left")
    msg_label.pack(pady=4, padx=18)

    btn_frame = tk.Frame(root)
    btn_frame.pack(pady=10)

    def on_submit():
        msg_label.config(fg="#0f766e")
        msg_var.set("Đang kết nối tới máy chủ...")
        root.update_idletasks()
        ok, msg = enroll_device(data_dir, server_var.get(), code_var.get(), name_var.get(), agree_var.get())
        if ok:
            result["ok"] = True
            root.destroy()
        else:
            msg_label.config(fg="#b91c1c")
            msg_var.set(msg)

    tk.Button(btn_frame, text="Ghép đôi & Bắt đầu", command=on_submit, bg="#0f766e", fg="white", padx=14, pady=4).pack(side="left", padx=6)
    tk.Button(btn_frame, text="Hủy", command=root.destroy, padx=14, pady=4).pack(side="left", padx=6)
    root.bind("<Return>", lambda _e: on_submit())
    root.mainloop()
    return result["ok"]


def main():
    p = argparse.ArgumentParser(description="Trình khởi chạy tự động 1 lệnh — Người Bạn Đồng Hành")
    p.add_argument("--server", default="", help="Địa chỉ Server (tự nhớ sau lần ghép đôi đầu)")
    p.add_argument("--data-dir", default="", help="Thư mục lưu agent.db (mặc định ./agent_data)")
    p.add_argument("--enroll", default="", help="Ghép đôi trực tiếp bằng mã 8 ký tự trên CLI")
    p.add_argument("--agree", action="store_true", help="Xác nhận đồng ý khi dùng --enroll trên CLI")
    p.add_argument("--dns-port", type=int, default=None, help="Cổng DNS cục bộ (tự chọn nếu bỏ trống)")
    p.add_argument("--ipc-port", type=int, default=LOCAL_IPC_PORT)
    p.add_argument("--manage-dns", action="store_true", help="Tự động trỏ DNS Windows về 127.0.0.1")
    p.add_argument("--no-manage-dns", action="store_true", help="Không tự đổi DNS hệ thống Windows kể cả khi chạy quyền Admin")
    p.add_argument("--elevate", action="store_true", help="Tự mở hộp thoại UAC xin quyền Administrator trên Windows để lọc web cổng 53")
    p.add_argument("--no-elevate", action="store_true", help="Không tự xin quyền Administrator trên Windows")
    p.add_argument("--os-lock", action="store_true", help="Khóa luôn phiên Windows (LockWorkStation) khi phụ huynh bấm khóa máy")
    p.add_argument("--no-gui", action="store_true", help="Chỉ chạy console, không mở cửa sổ Tkinter")
    p.add_argument("--tray-only", action="store_true", help="Chỉ mở giao diện Tray kết nối tới dịch vụ sẵn có")
    p.add_argument("--ca-file", default="", help="Tệp CA của máy chủ (PEM) để ghim chứng chỉ TLS")
    p.add_argument("--re-enroll", action="store_true", help="Xóa phiên ghép đôi cũ để nhập mã 8 ký tự mới")
    p.add_argument("--restart", action="store_true", help="Dừng bản agent đang chạy rồi mở bản mới, giữ nguyên ghép đôi")
    args = p.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    use_gui = (not args.no_gui) and _has_gui_display()
    if sys.platform == "win32" and _is_admin():
        print(f"[OGK] Đang khởi động chế độ Administrator (data_dir={data_dir})...", flush=True)

    if sys.platform == "win32" and not _is_admin():
        want_auto_elevate = (
            not args.elevate
            and not args.no_elevate
            and os.getenv("OGK_NO_ELEVATE") != "1"
            and not args.tray_only
            and not args.enroll
            and args.dns_port is None
            and not args.no_manage_dns
            and use_gui
        )
        if args.elevate or want_auto_elevate:
            forwarded = [a for a in sys.argv[1:] if a != "--elevate"]
            if "--no-elevate" not in forwarded:
                forwarded.append("--no-elevate")
            if "--data-dir" not in forwarded:
                forwarded.extend(["--data-dir", str(data_dir.resolve())])
            params = " ".join(["-u", "-m", "agent.start"] + [f'"{a}"' if " " in a else a for a in forwarded])
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, str(Path.cwd()), 1)
            if rc > 32:
                return
            if args.elevate:
                print("[OGK] Không thể nâng quyền Administrator qua UAC.", file=sys.stderr)
                sys.exit(1)
            print(
                "[OGK] Đã từ chối hộp thoại UAC — tiếp tục chạy không có quyền Administrator "
                "(lọc web trên trình duyệt chưa được bật).",
                file=sys.stderr,
            )

    if args.tray_only:   # tài khoản trẻ không có quyền ghi thư mục dữ liệu, chỉ mở giao diện
        if use_gui:
            TrayApp(ipc_port=args.ipc_port, data_dir=data_dir).run()
        else:
            print("[OGK] Không có màn hình để mở giao diện.", file=sys.stderr)
        return

    if sys.platform == "win32" and not _is_admin() and not _is_writable_dir(data_dir):
        if use_gui and check_ipc_state(args.ipc_port, data_dir) == "running":
            TrayApp(ipc_port=args.ipc_port, data_dir=data_dir).run()
            return
        print(
            f"[OGK] Máy đã ghép đôi và dữ liệu ở {data_dir} chỉ quản trị viên mở được. "
            "Hãy chạy lại bằng quyền Administrator.",
            file=sys.stderr,
        )
        sys.exit(1)

    data_dir.mkdir(parents=True, exist_ok=True)
    if args.ca_file:
        dest = pin_server_ca(data_dir, args.ca_file, args.server.strip())
        print(f"[OGK] Đã ghim CA của máy chủ vào {dest}")
    if (args.restart or args.re_enroll) and not stop_previous_agent(args.ipc_port, data_dir):
        print("[OGK] Chưa dừng được bản agent cũ — hãy đóng cửa sổ của nó rồi chạy lại.", file=sys.stderr)
    if args.re_enroll:
        db_path = data_dir / "agent.db"
        if db_path.exists():
            st = LocalStore(db_path)
            try:
                st.clear_enrollment(keep_server_url=True)
            finally:
                st.close()
    if (
        sys.platform == "win32" and _is_admin() and not args.tray_only
        and DEFAULT_BACKUP_PATH.exists() and check_ipc_state(args.ipc_port, data_dir) == "down"
    ):
        # Lần chạy trước bị tắt đột ngột: DNS còn trỏ 127.0.0.1 nên chưa thể phân giải tên miền của Server
        print("[OGK] Đang khôi phục DNS còn sót từ lần chạy trước...", flush=True)
        try:
            WindowsDNSManager(register_atexit=False).restore(force=True)
        except Exception as e:
            print(f"[OGK] Chưa khôi phục được DNS cũ: {e}", file=sys.stderr)
    enrolled, saved_server = is_enrolled(data_dir)
    server_url = args.server.strip() or saved_server or DEFAULT_SERVER_URL
    if enrolled and not args.enroll:
        print(f"[OGK] Đang kiểm tra kết nối tới {server_url}...", flush=True)
        if not verify_enrollment_online(data_dir, server_url):
            print(
                "[OGK] Phiên ghép đôi cũ đã bị thu hồi hoặc Server đã đặt lại CSDL — vui lòng nhập mã ghép đôi mới.",
                file=sys.stderr,
            )
            enrolled = False
            server_url = args.server.strip() or saved_server or DEFAULT_SERVER_URL

    if args.enroll:
        agreed = args.agree
        if not agreed and sys.stdin.isatty():
            ans = input("Em đã đọc giải thích minh bạch và đồng ý ghép đôi? (y/N): ").strip().lower()
            agreed = ans in ("y", "yes", "co", "có")
        ok, msg = enroll_device(data_dir, server_url, args.enroll, socket.gethostname(), agreed)
        print(msg, file=(sys.stdout if ok else sys.stderr))
        if not ok:
            sys.exit(1)
        enrolled, saved_server = is_enrolled(data_dir)
        server_url = args.server.strip() or saved_server or DEFAULT_SERVER_URL

    if not enrolled:
        ok = prompt_enroll_gui(data_dir, server_url) if use_gui else prompt_enroll_cli(data_dir, server_url)
        if not ok:
            return
        enrolled, saved_server = is_enrolled(data_dir)
        server_url = args.server.strip() or saved_server or DEFAULT_SERVER_URL

    ipc_state, status_info = get_ipc_status(args.ipc_port, data_dir)
    if (
        ipc_state == "running"
        and _is_admin()
        and args.dns_port in (None, 53)
        and not status_info.get("dns_system_active", False)
    ):
        print("[OGK] Phát hiện tiến trình Agent cũ chưa bật DNS hệ thống — đang nâng cấp sang chế độ Administrator (cổng 53)...")
        shutdown_ipc_runner(args.ipc_port, data_dir)
        ipc_state, status_info = get_ipc_status(args.ipc_port, data_dir)
    if ipc_state == "running":
        if not use_gui:
            print("[OGK] Dịch vụ Agent đang chạy sẵn trên cổng IPC.")
            return
        TrayApp(ipc_port=args.ipc_port, data_dir=data_dir).run()
        return

    eff_ipc_port = args.ipc_port
    if ipc_state == "foreign":
        print(
            f"[OGK] Cổng IPC {args.ipc_port} đang bị giữ bởi tiến trình cũ khác khóa token — "
            "tự động cấp cổng IPC mới để tránh lỗi 403.",
            file=sys.stderr,
        )
        eff_ipc_port = 0

    dns_port = pick_dns_port(args.dns_port)
    auto_win_dns = (sys.platform == "win32" and _is_admin() and dns_port == 53 and not args.no_manage_dns)
    eff_manage_dns = bool(args.manage_dns or auto_win_dns)

    if sys.platform == "win32" and not _is_admin():
        print(
            "[OGK] LƯU Ý: Đang chạy không có quyền Administrator nên Windows không cho mở cổng DNS 53 "
            "(chặn web trên trình duyệt chưa bật). Để chặn web, hãy mở PowerShell 'Run as Administrator' "
            "hoặc chạy: python -m agent.start --elevate"
        )

    runner = AgentRunner(
        server_url=server_url,
        data_dir=data_dir,
        dns_port=dns_port,
        ipc_port=eff_ipc_port,
        manage_dns=eff_manage_dns,
        hosts_fallback=(
            sys.platform == "win32" and _is_admin() and not eff_manage_dns
            and args.dns_port is None and not args.no_manage_dns
        ),
        os_lock=(args.os_lock or os.getenv("OGK_OS_LOCK") == "1"),
    )
    if not use_gui:
        print(f"[OGK] Agent đang chạy (server={server_url}, dns_port={dns_port}, data_dir={data_dir})")
        try:
            runner.run_forever()
        except KeyboardInterrupt:
            runner.stop()
        return

    t = threading.Thread(target=runner.run_forever, daemon=True)
    t.start()
    deadline = time.monotonic() + 2.0
    while runner._ipc_srv is None and time.monotonic() < deadline and t.is_alive():
        time.sleep(0.05)

    print(f"[OGK] Đã bật Agent (dns_port={runner.dns.bound_port}, ipc_port={runner.bound_ipc_port}, data_dir={data_dir})", flush=True)
    try:
        tray = TrayApp(ipc_port=runner.bound_ipc_port, data_dir=data_dir)
        tray.run()
        if tray.icon_failed:
            runner.stop_for_missing_icon()
    except Exception:
        import traceback
        traceback.print_exc()
    finally:
        runner.stop()


if __name__ == "__main__":
    main()
