"""Kiểm thử WindowsDNSManager, tích hợp rollback DNS trong AgentRunner và PowerShell scripts."""
import ast
import atexit
from pathlib import Path
import subprocess
import sys
import threading
from unittest.mock import MagicMock, patch

import pytest

from agent import service as agent_service
from agent.service import AgentRunner
from agent.win_dns import WindowsDNSManager

REPO_ROOT = Path(__file__).resolve().parent.parent
WINDOWS_DNS_PS1 = REPO_ROOT / "scripts" / "windows_dns.ps1"
OGK_SERVICE_PS1 = REPO_ROOT / "scripts" / "ogk_service.ps1"
SERVICE_PY = REPO_ROOT / "agent" / "service.py"
WIN_SERVICE_PY = REPO_ROOT / "agent" / "win_service.py"


def _make_completed(cmd, rc=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args=cmd, returncode=rc, stdout=stdout, stderr=stderr)


def _assert_powershell_balanced(script_text: str, filename: str):
    """Kiểm tra cân bằng ngoặc {}, (), [] và chuỗi nháy đơn/kép trong script PowerShell."""
    stack: list[str] = []
    pairs = {"{": "}", "(": ")", "[": "]"}
    closers = set(pairs.values())
    in_single = False
    in_double = False
    i = 0
    n = len(script_text)

    while i < n:
        ch = script_text[i]
        if in_single:
            if ch == "'":
                if i + 1 < n and script_text[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == "`" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch == "#":
            while i < n and script_text[i] != "\n":
                i += 1
            continue
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        elif ch in pairs:
            stack.append(pairs[ch])
        elif ch in closers:
            assert stack and stack[-1] == ch, f"{filename}: Ngoặc không khớp tại vị trí {i} ('{ch}')"
            stack.pop()
        i += 1

    assert not in_single, f"{filename}: Chuỗi nháy đơn chưa đóng"
    assert not in_double, f"{filename}: Chuỗi nháy kép chưa đóng"
    assert not stack, f"{filename}: Thiếu ngoặc đóng {stack}"


def test_win_dns_noop_on_linux():
    calls = []
    mgr = WindowsDNSManager(
        platform="linux",
        runner=lambda cmd, **kw: calls.append(cmd),
        register_atexit=False,
    )
    assert mgr.enable() is False
    assert mgr.restore() is False
    assert mgr.status() is None
    with mgr as entered:
        assert entered is mgr
    assert calls == []


def test_win_dns_commands_on_win32():
    calls = []

    def fake_runner(cmd, **kw):
        calls.append(cmd)
        action = cmd[cmd.index("-Action") + 1]
        return _make_completed(cmd, rc=0, stdout=f"status-{action}")

    mgr = WindowsDNSManager(
        dns_address="127.0.0.1",
        script_path="C:\\OGK\\scripts\\windows_dns.ps1",
        backup_path="C:\\ProgramData\\OpenGuardKids\\dns_backup.json",
        runner=fake_runner,
        platform="win32",
        register_atexit=False,
    )
    assert mgr.enable() is True
    assert mgr.status() == "status-status"
    assert mgr.restore() is True

    assert len(calls) == 3
    for cmd, expected_action in zip(calls, ["enable", "status", "restore"]):
        assert cmd[:7] == [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            "C:\\OGK\\scripts\\windows_dns.ps1",
        ]
        assert cmd[cmd.index("-Action") + 1] == expected_action
        assert cmd[cmd.index("-DnsAddress") + 1] == "127.0.0.1"
        assert cmd[cmd.index("-BackupPath") + 1] == "C:\\ProgramData\\OpenGuardKids\\dns_backup.json"


def test_win_dns_restore_idempotent_and_re_enable():
    actions = []

    def fake_runner(cmd, **kw):
        actions.append(cmd[cmd.index("-Action") + 1])
        return _make_completed(cmd, rc=0)

    mgr = WindowsDNSManager(runner=fake_runner, platform="win32", register_atexit=False)
    assert mgr.enable() is True
    assert mgr.restore() is True
    assert mgr.restore() is False  # idempotent
    assert mgr.restore(force=True) is True  # force vẫn chạy lại
    assert mgr.enable() is True
    assert mgr.restore() is True
    assert actions == ["enable", "restore", "restore", "enable", "restore"]


def test_win_dns_direct_restore_without_enable():
    actions = []
    mgr = WindowsDNSManager(
        runner=lambda cmd, **kw: (actions.append(cmd[cmd.index("-Action") + 1]), _make_completed(cmd))[1],
        platform="win32",
        register_atexit=False,
    )
    assert mgr.restore() is True
    assert mgr.restore() is False
    assert actions == ["restore"]


def test_win_dns_context_manager_restores_on_exception():
    actions = []
    mgr = WindowsDNSManager(
        runner=lambda cmd, **kw: (actions.append(cmd[cmd.index("-Action") + 1]), _make_completed(cmd))[1],
        platform="win32",
        register_atexit=False,
    )
    with pytest.raises(RuntimeError, match="boom"):
        with mgr:
            raise RuntimeError("boom")
    assert actions == ["enable", "restore"]


def test_win_dns_raises_on_nonzero_exit():
    mgr = WindowsDNSManager(
        runner=lambda cmd, **kw: _make_completed(cmd, rc=1, stderr="Access denied"),
        platform="win32",
        register_atexit=False,
    )
    with pytest.raises(RuntimeError, match="Access denied"):
        mgr.enable()


def test_win_dns_atexit_registered_and_guarded():
    actions = []
    with patch.object(atexit, "register") as mock_reg:
        mgr = WindowsDNSManager(
            runner=lambda cmd, **kw: (actions.append(cmd[cmd.index("-Action") + 1]), _make_completed(cmd))[1],
            platform="win32",
            register_atexit=True,
        )
        assert mock_reg.call_count == 1
        cb = mock_reg.call_args.args[0]

    # Chưa enable -> atexit không gọi restore
    cb()
    assert actions == []

    # Sau khi enable -> atexit gọi restore đúng 1 lần
    mgr.enable()
    cb()
    cb()
    assert actions == ["enable", "restore"]


def test_agent_runner_rollback_on_exception(tmp_path):
    dns_mgr = MagicMock()
    runner = AgentRunner(
        data_dir=tmp_path,
        dns_port=0,
        ipc_port=0,
        manage_dns=True,
        dns_manager=dns_mgr,
    )
    try:
        with patch.object(runner, "sync_policy_now", return_value=True), \
             patch.object(runner, "_start_ipc"), \
             patch.object(runner, "_ws_thread"), \
             patch.object(runner.dns, "start"), \
             patch.object(runner.tracker, "tick", side_effect=RuntimeError("crash")):
            with pytest.raises(RuntimeError, match="crash"):
                runner.run_forever()
    finally:
        runner.store.close()

    dns_mgr.enable.assert_called_once()
    dns_mgr.restore.assert_called_once()


def test_agent_runner_no_enable_if_dns_bind_fails(tmp_path):
    dns_mgr = MagicMock()
    runner = AgentRunner(
        data_dir=tmp_path,
        dns_port=53,
        ipc_port=0,
        manage_dns=True,
        dns_manager=dns_mgr,
    )
    runner.stop_event = threading.Event()
    runner.stop_event.set()
    try:
        with patch.object(runner, "sync_policy_now", return_value=True), \
             patch.object(runner, "_start_ipc"), \
             patch.object(runner, "_ws_thread"), \
             patch.object(runner.dns, "start", side_effect=OSError("Permission denied")):
            runner.run_forever()
    finally:
        runner.store.close()

    dns_mgr.enable.assert_not_called()
    dns_mgr.restore.assert_called_once()


def test_agent_runner_stop_restores_dns(tmp_path):
    dns_mgr = MagicMock()
    runner = AgentRunner(
        data_dir=tmp_path,
        dns_port=0,
        ipc_port=0,
        manage_dns=True,
        dns_manager=dns_mgr,
    )
    with patch.object(runner.dns, "stop") as mock_dns_stop:
        runner.stop()
    dns_mgr.restore.assert_called_once()
    mock_dns_stop.assert_called_once()


def test_agent_runner_manage_dns_false_skips_dns_manager(tmp_path):
    dns_mgr = MagicMock()
    runner = AgentRunner(
        data_dir=tmp_path,
        dns_port=0,
        ipc_port=0,
        manage_dns=False,
        dns_manager=dns_mgr,
    )
    runner.stop_event.set()
    with patch.object(runner, "sync_policy_now", return_value=True), \
         patch.object(runner, "_start_ipc"), \
         patch.object(runner, "_ws_thread"), \
         patch.object(runner.dns, "start"):
        runner.run_forever()
        runner.stop()

    dns_mgr.enable.assert_not_called()
    dns_mgr.restore.assert_not_called()


def test_ogk_service_class_ast_and_cli_flags():
    src = WIN_SERVICE_PY.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(WIN_SERVICE_PY))

    svc_classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "OGKService"]
    assert len(svc_classes) == 1
    svc = svc_classes[0]

    svc_name = None
    for stmt in svc.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "_svc_name_":
                    svc_name = ast.literal_eval(stmt.value)
    assert svc_name == "OGKService"

    # Kiểm tra OGKService bật manage_dns=(dns_port == 53)
    assert "manage_dns=(dns_port == 53)" in src
    assert "require_tray=True" in src


def test_cli_reset_dns_invokes_restore():
    mock_mgr = MagicMock()
    with patch.object(sys, "argv", ["agent.service", "--reset-dns"]), \
         patch.object(agent_service, "WindowsDNSManager", return_value=mock_mgr):
        agent_service.main()
    mock_mgr.restore.assert_called_once_with(force=True)


def test_cli_console_manage_dns_flag():
    mock_runner = MagicMock()
    with patch.object(sys, "argv", ["agent.service", "--console", "--manage-dns", "--dns-port", "5353"]), \
         patch.object(agent_service, "AgentRunner", return_value=mock_runner) as mock_cls:
        agent_service.main()
    assert mock_cls.call_args.kwargs["manage_dns"] is True
    assert mock_cls.call_args.kwargs["dns_port"] == 5353
    mock_runner.run_forever.assert_called_once()


def test_windows_dns_ps1_structure_and_balance():
    assert WINDOWS_DNS_PS1.is_file()
    content = WINDOWS_DNS_PS1.read_text(encoding="utf-8")
    _assert_powershell_balanced(content, WINDOWS_DNS_PS1.name)

    for token in [
        "ValidateSet('enable', 'restore', 'status', 'watch')",
        "Watch-OgkOwner",
        '"127.0.0.1"',
        "dns_backup.json",
        "Security.Principal.WindowsPrincipal",
        "WindowsBuiltInRole]::Administrator",
        "Get-NetAdapter",
        "Status -eq 'Up'",
        "Tcpip\\Parameters\\Interfaces\\",
        "NameServer",
        "Set-DnsClientServerAddress",
        "-ResetServerAddresses",
        "Test-Path -LiteralPath $BackupPath",
        "ConvertTo-Json",
        "ConvertFrom-Json",
        "Remove-Item -LiteralPath $BackupPath",
    ]:
        assert token in content, f"Thiếu thành phần bắt buộc '{token}' trong windows_dns.ps1"


def test_ogk_service_ps1_structure_and_balance():
    assert OGK_SERVICE_PS1.is_file()
    content = OGK_SERVICE_PS1.read_text(encoding="utf-8")
    _assert_powershell_balanced(content, OGK_SERVICE_PS1.name)

    for token in [
        "ValidateSet('install', 'start', 'stop', 'restart', 'uninstall', 'status')",
        '$ServiceName = "OGKService"',
        "Security.Principal.WindowsPrincipal",
        "WindowsBuiltInRole]::Administrator",
        "$PythonExe",
        "$AgentDir",
        "win_service.py",
        "sc.exe failure",
        "sc.exe failureflag",
        "restart/5000/restart/10000/run/30000",
        "windows_dns.ps1",
        "restore",
        "status",
    ]:
        assert token in content, f"Thiếu thành phần bắt buộc '{token}' trong ogk_service.ps1"

    # Service dừng thì giao diện của trẻ vẫn mở: khởi động lại và gỡ cài đặt đều phải đóng nó
    for name in ("Restart-OgkService", "Uninstall-OgkService"):
        body = content.split(f"function {name} {{", 1)[1].split("\nfunction ", 1)[0]
        assert "Close-OgkWindows" in body, name
