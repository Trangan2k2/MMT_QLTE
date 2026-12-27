"""Hồi quy ca B2: trên màn hình khóa phải bấm và gửi được yêu cầu xin thêm giờ."""
from unittest.mock import MagicMock

import pytest

from agent import tray_ui
from agent.win_lock import SWP_NOACTIVATE, pin_window_all_virtual_desktops

tk = pytest.importorskip("tkinter")


@pytest.fixture
def app(monkeypatch):
    try:
        tk.Tk().destroy()
    except tk.TclError:
        pytest.skip("không có màn hình")
    sent = []
    monkeypatch.setattr(tray_ui.TrayApp, "_ipc_post", lambda _s, path, data, **_k: sent.append((path, data)))
    a = tray_ui.TrayApp(ipc_token="t", require_icon=False)
    monkeypatch.setattr(a, "_poll", lambda: None)
    a.sent = sent
    yield a
    a._hide_lock_screen()
    a.root.destroy()


def _button(widget, text):
    for w in widget.winfo_children():
        if isinstance(w, tk.Button) and text in w.cget("text"):
            return w
        found = _button(w, text)
        if found is not None:
            return found
    return None


def _lock(app):
    app._show_lock_screen("quota", 16, 15)
    app.root.update()


def test_request_is_sent_from_lock_screen_without_dialog(app, monkeypatch):
    for name in ("askinteger", "askstring"):
        monkeypatch.setattr(tray_ui.simpledialog, name, lambda *a, **k: pytest.fail("không được mở hộp thoại riêng"))
    _lock(app)
    _button(app._lock_win, "Xin thêm giờ").invoke()
    app.root.update()
    assert app._lock_form.winfo_ismapped()
    app._lock_reason_var.set("Làm nốt bài tập")
    app._lock_send_btn.invoke()
    assert app.sent == [("/request", {"kind": "more_time", "minutes": 15, "reason": "Làm nốt bài tập"})]
    assert "Đã gửi" in app._lock_msg_var.get()
    assert not app._lock_form.winfo_manager()


@pytest.mark.parametrize("mins, reason", [("4", "x"), ("121", "x"), ("abc", "x"), ("15", "  ")])
def test_invalid_request_is_not_sent(app, mins, reason):
    _lock(app)
    app.ask_more_time()
    app._lock_minutes_var.set(mins)
    app._lock_reason_var.set(reason)
    app._submit_lock_request()
    assert app.sent == [] and app._lock_msg_var.get()


def test_send_error_keeps_form_and_text(app, monkeypatch):
    def fail(*_a):
        raise RuntimeError("mất mạng")

    _lock(app)
    app.ask_more_time()
    monkeypatch.setattr(app, "_ipc_post", fail)
    app._lock_reason_var.set("Làm bài")
    app._submit_lock_request()
    assert "mất mạng" in app._lock_msg_var.get()
    assert app._lock_reason_var.get() == "Làm bài" and app._lock_form.winfo_manager()


def test_dialog_open_before_lock_does_not_swallow_clicks(app):
    """Em đang mở hộp thoại thì hết giờ: grab của hộp thoại phải được gỡ khi màn hình khóa hiện."""
    seen = {}

    def lock_now():
        seen["grab_before"] = app.root.grab_current() is not None
        _lock(app)
        seen["grab_after"] = app.root.grab_current()

    app.root.after(500, lock_now)
    app.ask_more_time()   # chỉ trả về khi hộp thoại đã đóng
    assert seen == {"grab_before": True, "grab_after": None}
    assert app._dialog_open is False and app.sent == []


def test_lock_window_respawns_once_per_desktop_switch(app, monkeypatch):
    _lock(app)
    app.ask_more_time()
    app._lock_reason_var.set("đang gõ")
    first = app._lock_win
    monkeypatch.setattr(tray_ui.sys, "platform", "win32")
    monkeypatch.setattr(tray_ui, "is_window_on_current_desktop", lambda _h: False)
    monkeypatch.setattr(tray_ui, "pin_window_all_virtual_desktops", lambda _h: True)
    app._maintain_lock_window()
    second = app._lock_win
    app._maintain_lock_window()
    assert second is not first and app._lock_win is second
    assert app._lock_form.winfo_manager() and app._lock_reason_var.get() == "đang gõ"


def test_pinning_does_not_steal_focus():
    u32 = MagicMock()
    u32.GetWindowLongPtrW.return_value = 0
    assert pin_window_all_virtual_desktops(1, platform="win32", user32=u32)
    assert u32.SetWindowPos.call_args.args[-1] & SWP_NOACTIVATE


def test_revoked_lock_screen_offers_pairing_instead_of_request(app):
    _lock(app)
    assert app._lock_ask_btn.winfo_ismapped() and not app._lock_pair_form.winfo_ismapped()
    app.ask_more_time()
    app._show_lock_screen("parent", 16, 15, revoked=True)   # bị thu hồi khi màn hình khóa đang mở
    app.root.update()
    assert app._lock_pair_form.winfo_ismapped()
    assert not app._lock_ask_btn.winfo_ismapped() and not app._lock_form.winfo_ismapped()

    app._lock_code_var.set("ABC")
    app._lock_pair_btn.invoke()
    assert app.sent == [] and "8 ký tự" in app._lock_msg_var.get()
    app._lock_code_var.set(" abcd2345 ")
    app._lock_pair_btn.invoke()
    assert app.sent == [("/re-enroll", {"code": "ABCD2345"})]
    assert app._lock_win.winfo_exists()   # chỉ agent mới được mở khóa, giao diện không tự đóng

    app._show_lock_screen("schedule", 0, 15)   # ghép xong nhưng ngoài khung giờ: lại xin thêm giờ được
    app.root.update()
    assert app._lock_ask_btn.winfo_ismapped() and not app._lock_pair_form.winfo_ismapped()


def test_pairing_error_keeps_code(app, monkeypatch):
    def fail(*_a, **_k):
        raise RuntimeError("Mã ghép đôi không hợp lệ")

    app._show_lock_screen("parent", 0, 15, revoked=True)
    monkeypatch.setattr(app, "_ipc_post", fail)
    app._lock_code_var.set("ABCD2345")
    app._submit_lock_pair()
    assert "không hợp lệ" in app._lock_msg_var.get() and app._lock_code_var.get() == "ABCD2345"


@pytest.mark.parametrize("reason", ["parent", "schedule"])
def test_parent_or_schedule_lock_asks_unlock_not_time(app, reason):
    _lock(app)
    app.ask_more_time()
    app._show_lock_screen(reason, 16, 15)   # lý do khóa đổi khi ô nhập đang mở
    app.root.update()
    assert "Xin mở khóa" in app._lock_ask_btn.cget("text")
    assert not app._lock_minutes_entry.winfo_ismapped() and app._lock_reason_entry.winfo_ismapped()
    app._lock_minutes_var.set("")
    app._lock_reason_var.set("Nộp bài")
    app._lock_send_btn.invoke()
    assert app.sent == [("/request", {"kind": "unlock", "subject": reason, "reason": "Nộp bài"})]
    _lock(app)   # sau đó hết giờ: quay lại xin thêm giờ
    app.ask_more_time()
    app.root.update()
    assert "Xin thêm giờ" in app._lock_ask_btn.cget("text") and app._lock_minutes_entry.winfo_ismapped()
