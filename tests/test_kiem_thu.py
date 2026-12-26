"""Trang ghi kết quả kiểm thử: chỉ được đổi đúng ô kết quả trong tệp .md."""
import http.client
import importlib.util
import json
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("kiem_thu", ROOT / "scripts" / "kiem_thu.py")
kt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kt)

MD = ("| Mã | Thao tác | Kết quả |\r\n| --- | --- | --- |\r\n| A1 | gõ `a` | Chưa thử |\r\n"
      "| A2 | b |  |\r\n\r\n**Gỡ:** xong. Kết quả: Chưa thử\r\n- [ ] ảnh A1\r\n")


@pytest.fixture
def md(tmp_path):
    p = tmp_path / "k.md"
    p.write_bytes(MD.encode())
    return p


@pytest.mark.parametrize("line, value, before, after", [
    (2, "Đạt", "| Chưa thử |", "| Đạt |"),
    (2, "Không đạt — lỗi a|b\nc", "| Chưa thử |", "| Không đạt — lỗi a\\|b c |"),
    (5, "Đạt", "Kết quả: Chưa thử", "Kết quả: Đạt"),
    (6, "x", "- [ ]", "- [x]"),
])
def test_only_target_cell_changes(md, line, value, before, after):
    head = kt.split_line(MD.split("\r\n")[line])[0]
    assert kt.save_result(md, line, head, value)
    assert md.read_bytes().decode() == MD.replace(before, after, 1)


def test_note_with_pipe_survives_repeated_saves(md):
    head = kt.split_line(MD.split("\r\n")[2])[0]
    for _ in range(2):
        assert kt.save_result(md, 2, head, "Không đạt — a|b")
        value = kt.split_line(md.read_bytes().decode().split("\r\n")[2])[1]
        assert value == "Không đạt — a\\|b"
        assert 'value="a|b"' in kt.render(md.read_text(encoding="utf-8"))


def test_moved_line_is_refused(md):
    assert not kt.save_result(md, 3, "| A1 | gõ `a` |", "Đạt")
    assert not kt.save_result(md, 99, "x", "Đạt")
    assert md.read_bytes().decode() == MD


def test_server_saves_and_rejects_foreign_requests(md):
    srv = kt.make_server(md, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(method, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
        c.request(method, path, body, headers or {})
        return c.getresponse().status

    body = json.dumps({"line": 2, "head": "| A1 | gõ `a` |", "value": "Đạt"})
    try:
        assert call("GET", "/") == 200
        assert call("GET", "/", {"Host": "evil.example"}) == 404
        assert call("POST", "/save", {}, body) == 403
        assert md.read_bytes().decode() == MD
        assert call("POST", "/save", {"X-Kiem-Thu": "1"}, body) == 200
        assert "| A1 | gõ `a` | Đạt |" in md.read_text(encoding="utf-8")
    finally:
        srv.shutdown()
        srv.server_close()


def test_real_plan_has_a_control_for_every_case():
    if not kt.DEFAULT_MD.is_file():
        pytest.skip("không có tệp kịch bản")
    page = kt.render(kt.DEFAULT_MD.read_text(encoding="utf-8"))
    assert page.count('class="rs"') == 39 and page.count('class="free"') == 16
