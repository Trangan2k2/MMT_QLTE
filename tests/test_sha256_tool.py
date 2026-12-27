import hashlib
import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from agent import hash_tool
from app.main import app

NODE_BIN = shutil.which("node")
CHILD_HTML = Path(__file__).resolve().parent.parent / "app" / "templates" / "child.html"


def _csrf(html: str) -> str:
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


def _setup_child(client: TestClient, email: str = "sha256@b.vn") -> tuple[int, str]:
    client.post("/register", data={"email": email, "password": "matkhau-dai-123"}, follow_redirects=False)
    r = client.get("/dashboard")
    tok = _csrf(r.text)
    r = client.post("/children", data={"csrf": tok, "name": "Bé Hash", "age": 10}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    return cid, _csrf(r.text)


def test_cli_default_json_raw_and_multiple(tmp_path, capsys):
    f1 = tmp_path / "game.exe"
    f2 = tmp_path / "study.exe"
    b1 = b"MZ-sample-binary-payload-1"
    b2 = bytes(range(256))
    f1.write_bytes(b1)
    f2.write_bytes(b2)
    h1 = hashlib.sha256(b1).hexdigest()
    h2 = hashlib.sha256(b2).hexdigest()

    # Default output
    assert hash_tool.main([str(f1)]) == 0
    out = capsys.readouterr().out
    assert "game.exe" in out and h1 in out and str(f1) in out

    # --json single file
    assert hash_tool.main(["--json", str(f1)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {"path": str(f1), "exe": "game.exe", "sha256": h1}

    # --json multiple files
    assert hash_tool.main(["--json", str(f1), str(f2)]) == 0
    items = json.loads(capsys.readouterr().out)
    assert items == [
        {"path": str(f1), "exe": "game.exe", "sha256": h1},
        {"path": str(f2), "exe": "study.exe", "sha256": h2},
    ]

    # --raw multiple files
    assert hash_tool.main(["--raw", str(f1), str(f2)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [h1, h2]


def test_cli_module_invocation_and_errors(tmp_path, capsys):
    missing = tmp_path / "nope.exe"
    assert hash_tool.main([str(missing)]) != 0
    assert "Không tìm thấy file" in capsys.readouterr().err

    assert hash_tool.main([str(tmp_path)]) != 0
    assert "thư mục" in capsys.readouterr().err

    assert hash_tool.main([]) != 0
    assert capsys.readouterr().err != ""

    # Subprocess `python -m agent.hash_tool --raw <file>`
    sample = tmp_path / "app.exe"
    sample.write_bytes(b"hello world")
    expected = hashlib.sha256(b"hello world").hexdigest()
    proc = subprocess.run(
        [sys.executable, "-m", "agent.hash_tool", "--raw", str(sample)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == expected


def test_cli_pick_with_mocked_tkinter(tmp_path, monkeypatch, capsys):
    sample = tmp_path / "picked.exe"
    sample.write_bytes(b"picked-exe-data")
    expected = hashlib.sha256(b"picked-exe-data").hexdigest()

    fake_root = MagicMock()
    fake_tk = types.ModuleType("tkinter")
    fake_tk.Tk = MagicMock(return_value=fake_root)
    fake_dialog = types.ModuleType("tkinter.filedialog")
    fake_dialog.askopenfilename = MagicMock(return_value=str(sample))
    fake_msg = types.ModuleType("tkinter.messagebox")
    fake_msg.showinfo = MagicMock()
    fake_tk.filedialog = fake_dialog
    fake_tk.messagebox = fake_msg

    monkeypatch.setitem(sys.modules, "tkinter", fake_tk)
    monkeypatch.setitem(sys.modules, "tkinter.filedialog", fake_dialog)
    monkeypatch.setitem(sys.modules, "tkinter.messagebox", fake_msg)

    assert hash_tool.main(["--pick", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"path": str(sample), "exe": "picked.exe", "sha256": expected}
    fake_dialog.askopenfilename.assert_called_once()
    fake_root.clipboard_clear.assert_called_once()
    fake_root.clipboard_append.assert_called_once_with(expected)
    fake_msg.showinfo.assert_called_once()
    fake_root.destroy.assert_called_once()

    # Cancel dialog -> exit 0 without error
    fake_dialog.askopenfilename.return_value = ""
    assert hash_tool.main(["--pick"]) == 0
    assert "hủy" in capsys.readouterr().err.lower()

    # Headless clipboard error does not fail
    fake_dialog.askopenfilename.return_value = str(sample)
    fake_root.clipboard_clear.side_effect = RuntimeError("no display clipboard")
    assert hash_tool.main(["--pick", "--raw"]) == 0
    assert capsys.readouterr().out.strip() == expected


def test_apps_tab_html_has_exe_picker_and_js():
    client = TestClient(app)
    cid, _ = _setup_child(client)
    resp = client.get(f"/children/{cid}?tab=apps")
    assert resp.status_code == 200
    html = resp.text

    m = re.search(r'<input[^>]*type="file"[^>]*>', html)
    assert m is not None, "Missing <input type='file'> on apps tab"
    tag = m.group(0)
    assert 'accept=".exe"' in tag
    assert 'name="' not in tag, "File input must not upload file to server"

    assert f'action="/children/{cid}/apps/add"' in html
    assert "crypto.subtle.digest" in html
    assert "function sha256Fallback" in html
    assert "pollLive" in html


@pytest.mark.skipif(not NODE_BIN, reason="cần Node.js")
def test_js_sha256_fallback_matches_hashlib_via_node():
    html = CHILD_HTML.read_text(encoding="utf-8")
    # Extract the K constant, rotr, and sha256Fallback from child.html
    m = re.search(
        r"(const K = new Uint32Array\(\[.*?function sha256Fallback\(buffer\) \{.*?\n  \})",
        html,
        re.DOTALL,
    )
    assert m is not None, "Could not extract sha256Fallback from child.html"
    js_impl = m.group(1)

    vectors = [
        b"",
        b"abc",
        b"a" * 55,
        b"a" * 56,
        b"a" * 64,
        b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
        b"OpenGuardKids-SHA256-multi-block-" * 10,
        "Người Bạn Đồng Hành — kiểm tra UTF-8 tiếng Việt 🔐".encode("utf-8"),
        bytes(range(256)),
        bytes((i * 37 + 13) % 256 for i in range(1500)),
    ]

    b64_inputs = [v.hex() for v in vectors]
    driver = (
        f"{js_impl}\n"
        f"const inputs = {json.dumps(b64_inputs)};\n"
        "const out = inputs.map((h) => sha256Fallback(Buffer.from(h, 'hex')));\n"
        "console.log(JSON.stringify(out));\n"
    )
    proc = subprocess.run(
        [NODE_BIN, "-e", driver],
        capture_output=True,
        text=True,
        check=True,
    )
    js_hashes = json.loads(proc.stdout)
    py_hashes = [hashlib.sha256(v).hexdigest() for v in vectors]
    assert js_hashes == py_hashes
