"""Gỡ cài đặt hợp pháp (F4): phụ huynh nhập mật khẩu ngay trên máy của trẻ, máy chủ ghi lại sự kiện gỡ.

scripts/ogk_service.ps1 -Action uninstall gọi hai bước:
  authorize  hỏi email và mật khẩu, in phiếu gỡ cài đặt ra stdout (thông báo in ra stderr)
  finish     báo máy chủ đã gỡ xong rồi xóa token, luật và hàng đợi trên máy; phiếu lấy từ biến môi trường
"""
import argparse
import getpass
import os
import sys
from pathlib import Path

from .config import DEFAULT_DATA_DIR, DEFAULT_SERVER_URL
from .local_store import LocalStore
from .net_client import AgentNetClient

TICKET_ENV = "OGK_UNINSTALL_TICKET"
MAX_TRIES = 3


def _say(msg: str):
    print(f"[OGK] {msg}", file=sys.stderr, flush=True)


def _ask_email() -> str:
    print("Email phụ huynh: ", end="", file=sys.stderr, flush=True)   # stdout chỉ dành cho phiếu
    return input().strip()


def _ask_password() -> str:
    return getpass.getpass("Mật khẩu phụ huynh: ", stream=None if sys.platform == "win32" else sys.stderr)


def authorize(net: AgentNetClient, store: LocalStore, ask_email=_ask_email, ask_password=_ask_password) -> tuple[bool, str]:
    """Trả về (được phép gỡ, phiếu). Máy chưa ghép đôi hoặc đã bị phụ huynh thu hồi thì không cần mật khẩu."""
    if not store.get_kv("device_id"):
        _say("Máy chưa ghép đôi nên không cần mật khẩu phụ huynh.")
        return True, ""
    if net.check_session_status() == "revoked" and net.auth_revoked:
        _say("Phụ huynh đã thu hồi thiết bị này trên dashboard, cho phép gỡ.")
        return True, ""
    for _ in range(MAX_TRIES):
        ticket, err = net.authorize_uninstall(ask_email(), ask_password())
        if ticket:
            _say("Đã xác nhận phụ huynh.")
            return True, ticket
        _say(err)
        if not err.startswith("Sai email"):
            break
    return False, ""


def finish(net: AgentNetClient, store: LocalStore, ticket: str) -> bool:
    reported = net.finish_uninstall(ticket) if ticket else True
    if not reported:
        _say("Chưa báo được cho máy chủ. Hãy bấm «Thu hồi» thiết bị trên dashboard.")
    store.clear_enrollment()
    return reported


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Gỡ cài đặt OGK-Agent bằng mật khẩu phụ huynh")
    p.add_argument("step", choices=["authorize", "finish"])
    p.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    args = p.parse_args(argv)
    db = Path(args.data_dir) / "agent.db"
    if not db.exists():
        _say("Không có dữ liệu ghép đôi trên máy này.")
        return 0
    store = LocalStore(db)
    try:
        net = AgentNetClient(store.get_kv("server_url") or DEFAULT_SERVER_URL, store)
        if args.step == "finish":
            finish(net, store, os.getenv(TICKET_ENV, ""))
            return 0
        ok, ticket = authorize(net, store)
        if ok and ticket:
            print(ticket)
        return 0 if ok else 1
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
