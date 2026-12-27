"""agent_setup.sh: một lệnh để cập nhật, chuẩn bị .venv và mở lại agent mà không mất ghép đôi."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from agent import start

ROOT = Path(__file__).resolve().parents[1]
bash_only = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="cần bash trên Linux")


def _exe(path: Path, body: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def box(tmp_path):
    """Kho origin + bản clone, với python giả chỉ ghi lại lệnh được gọi."""
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "LOG": str(tmp_path / "log"),
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    env.pop("OGK_SETUP_UPDATED", None)
    origin, clone = tmp_path / "origin", tmp_path / "may be"   # tên có dấu cách

    def git(*args, cwd=origin):
        subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True)

    (origin / "agent").mkdir(parents=True)
    shutil.copy(ROOT / "agent_setup.sh", origin)
    (origin / "agent/requirements.txt").write_text("psutil\n")
    (origin / ".gitignore").write_text(".venv/\nagent_data/\n")
    git("init", "-b", "main")
    git("add", "-A")
    git("commit", "-m", "goc")
    git("clone", str(origin), str(clone), cwd=tmp_path)
    _exe(clone / ".venv/bin/python", 'echo "$*" >> "$LOG"\n')
    (clone / "agent_data").mkdir()
    (clone / "agent_data/agent.db").write_text("phien")

    def run(*args):
        (tmp_path / "log").write_text("")
        r = subprocess.run(["bash", str(clone / "agent_setup.sh"), *args], cwd=tmp_path, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        return r, (tmp_path / "log").read_text().splitlines()

    run.git, run.origin, run.clone, run.bin = git, origin, clone, tmp_path / "bin"
    return run


@bash_only
def test_plain_run_keeps_pairing_and_installs_once(box):
    r, calls = box()
    assert r.returncode == 0, r.stderr
    assert "pip install" in calls[0] and calls[1:] == ["-m agent.start --restart"]
    assert (box.clone / "agent_data/agent.db").read_text() == "phien"
    assert box()[1] == ["-m agent.start --restart"]


@bash_only
def test_new_pairs_again_and_other_flags_pass_through(box):
    box()
    assert box("--new", "--server", "http://a:8000")[1] == ["-m agent.start --restart --re-enroll --server http://a:8000"]


@bash_only
def test_updates_itself_and_reinstalls_when_requirements_change(box):
    box()
    script = box.origin / "agent_setup.sh"
    script.write_text(script.read_text().replace("Đang mở agent", "BẢN MỚI"))
    (box.origin / "agent/requirements.txt").write_text("psutil\nhttpx\n")
    box.git("commit", "-am", "moi")
    r, calls = box("--server", "http://a b")
    assert "BẢN MỚI" in r.stdout
    assert "pip install" in calls[0] and calls[1:] == ["-m agent.start --restart --server http://a b"]


@bash_only
def test_branch_switch_and_offline_still_runs(box):
    box.git("switch", "-c", "fix/x")
    (box.origin / "moi.txt").write_text("x")
    box.git("add", "-A")
    box.git("commit", "-m", "nhanh")
    assert box("--branch", "fix/x")[0].returncode == 0
    assert (box.clone / "moi.txt").exists()
    box.origin.rename(box.origin.with_name("mat_mang"))
    r, calls = box()
    assert r.returncode == 0 and "CẢNH BÁO" in r.stdout and calls == ["-m agent.start --restart"]


@bash_only
def test_running_service_is_restarted_instead_of_second_agent(box):
    box()
    _exe(box.bin / "sc.exe", 'echo "        STATE              : 4  RUNNING"\n')
    _exe(box.bin / "cygpath", 'echo "$2"\n')
    _exe(box.bin / "powershell.exe", 'echo "svc $OGK_ACTION" >> "$LOG"\n')
    assert box()[1] == ["svc restart"]
    assert box("--new")[1] == ["svc stop", "-m agent.start --restart --re-enroll"]


def test_close_leftover_windows_spares_itself(tmp_path):
    (tmp_path / "agent").mkdir()
    (tmp_path / "agent/__init__.py").write_text("")
    (tmp_path / "agent/tray_ui.py").write_text("import time; time.sleep(60)")
    old = subprocess.Popen([sys.executable, "-m", "agent.tray_ui"], cwd=tmp_path)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    real_iter = start.psutil.process_iter
    try:
        time.sleep(0.5)
        # chỉ xét tiến trình do test tạo, tránh đụng agent thật đang chạy trên máy
        start.psutil.process_iter = lambda attrs: [
            p for p in real_iter(attrs) if p.pid in (old.pid, other.pid, os.getpid())]
        assert start.close_leftover_windows() >= 1
        old.wait(timeout=5)
        assert other.poll() is None
    finally:
        start.psutil.process_iter = real_iter
        old.kill()
        other.kill()


def test_old_window_stays_when_old_agent_cannot_be_stopped(monkeypatch, tmp_path):
    closed = []
    monkeypatch.setattr(start, "close_leftover_windows", lambda: closed.append(1))
    monkeypatch.setattr(start, "shutdown_ipc_runner", lambda *a, **k: False)
    monkeypatch.setattr(start, "check_ipc_state", lambda *a: "running")
    assert start.stop_previous_agent(1, tmp_path) is False and closed == []
    monkeypatch.setattr(start, "check_ipc_state", lambda *a: "down")
    assert start.stop_previous_agent(1, tmp_path) is True and closed == [1]
