"""Hồi quy ca A3: một lỗi socket không được làm chết DNS proxy, và DNS chỉ được coi là đã khôi phục khi script thành công."""
import errno
import socket
import struct
import subprocess
import threading
from types import SimpleNamespace

import pytest

from agent.dns_proxy import DNSProxyServer
from agent.win_dns import WindowsDNSManager


def _query(domain: str) -> bytes:
    qname = b"".join(bytes([len(p)]) + p.encode("ascii") for p in domain.split(".")) + b"\x00"
    return struct.pack("!HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0) + qname + struct.pack("!HH", 1, 1)


class FlakySocket:
    """Socket thật, nhưng ném các lỗi cho trước ở những lần nhận đầu tiên (như Windows với WSAECONNRESET)."""

    def __init__(self, real: socket.socket, errors: list[OSError]):
        self._real = real
        self._errors = errors

    def _raise_next(self):
        if self._errors:
            raise self._errors.pop(0)

    def recvfrom(self, size):
        self._raise_next()
        return self._real.recvfrom(size)

    def accept(self):
        self._raise_next()
        return self._real.accept()

    def __getattr__(self, name):
        return getattr(self._real, name)


SOCKET_ERRORS = [
    ConnectionResetError(10054, "WSAECONNRESET"),
    OSError(errno.ENOBUFS, "hết bộ đệm"),
]


@pytest.mark.parametrize("err", SOCKET_ERRORS, ids=["connreset", "other"])
@pytest.mark.parametrize("kind", [socket.SOCK_DGRAM, socket.SOCK_STREAM], ids=["udp", "tcp"])
def test_listener_survives_socket_errors(kind, err):
    proxy = DNSProxyServer(lambda: {"custom_block": ["youtube.com"]}, catalog={})
    real = socket.socket(socket.AF_INET, kind)
    real.bind(("127.0.0.1", 0))
    real.settimeout(0.1)
    if kind == socket.SOCK_STREAM:
        real.listen(1)
    errors = [err, err]
    serve = proxy._serve_sock if kind == socket.SOCK_DGRAM else proxy._serve_tcp_sock
    t = threading.Thread(target=serve, args=(FlakySocket(real, errors),), daemon=True)
    t.start()
    try:
        with socket.socket(socket.AF_INET, kind) as c:
            c.settimeout(3)
            c.connect(real.getsockname())
            q = _query("youtube.com")
            if kind == socket.SOCK_DGRAM:
                c.send(q)
                resp = c.recv(512)
            else:
                c.sendall(struct.pack("!H", len(q)) + q)
                resp = c.recv(512)[2:]
        assert not errors
        assert resp[:2] == q[:2] and resp[3] & 0x0F == 3
        assert t.is_alive()
    finally:
        real.close()   # socket đóng thì luồng phải tự kết thúc, không lặp vô hạn
        t.join(timeout=2)
    assert not t.is_alive()


class FakeProc:
    def __init__(self, *results):
        self._results = list(results)

    def wait(self, timeout=None):
        r = self._results.pop(0)
        if r is None:
            raise subprocess.TimeoutExpired("powershell", timeout)
        return r


@pytest.fixture
def manager(tmp_path, monkeypatch):
    def make(*wait_results, sync_rc=0):
        calls = []

        def runner(cmd, **_kw):
            calls.append(cmd)
            return SimpleNamespace(returncode=sync_rc, stderr="lỗi")

        monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakeProc(*wait_results))
        m = WindowsDNSManager(
            hosts_path=tmp_path / "hosts", runner=runner, platform="win32", register_atexit=False
        )
        m._active = True
        return m, calls
    return make


def test_detached_restore_success_is_not_repeated(manager):
    m, calls = manager(0)
    assert m.restore_detached() is True
    assert m.restore() is False
    assert calls == []


def test_detached_restore_failure_falls_back(manager):
    m, calls = manager(1)
    assert m.restore_detached() is True
    assert len(calls) == 1 and "restore" in calls[0]
    assert m._restored and not m._active


def test_failed_fallback_is_not_marked_restored(manager):
    m, _calls = manager(1, sync_rc=1)
    with pytest.raises(RuntimeError):
        m.restore_detached()
    assert m._active and not m._restored


@pytest.mark.parametrize("final_rc, sync_runs", [(0, 0), (1, 1), (None, 1)], ids=["ok", "failed", "hung"])
def test_slow_detached_restore_is_checked_later(manager, final_rc, sync_runs):
    m, calls = manager(None, final_rc)
    assert m.restore_detached() is True
    assert m._active and not m._restored
    assert m.restore() is True
    assert len(calls) == sync_runs
    assert m._restored and not m._active


def test_watchdog_starts_before_enable_and_only_once(tmp_path):
    import os
    order, alive = [], {"v": None}

    def spawn(cmd, **kw):
        order.append(cmd)
        assert not kw["creationflags"] & 0x00000008   # DETACHED_PROCESS
        assert kw["creationflags"] & 0x08000000       # CREATE_NO_WINDOW
        return SimpleNamespace(poll=lambda: alive["v"])

    def runner(cmd, **_kw):
        order.append(cmd)
        return SimpleNamespace(returncode=0, stderr="")

    m = WindowsDNSManager(hosts_path=tmp_path / "hosts", runner=runner, spawner=spawn, platform="win32", register_atexit=False)
    m.enable()
    m.enable()   # đổi mạng: tiến trình canh còn sống thì không mở thêm
    alive["v"] = 0
    m.enable()   # tiến trình canh đã chết: mở lại
    assert [c[c.index("-Action") + 1] for c in order] == ["watch", "enable", "enable", "watch", "enable"]
    assert all(c[c.index("-OwnerPid") + 1] == str(os.getpid()) for c in order)


def test_watchdog_failure_does_not_block_enable(tmp_path):
    def spawn(*_a, **_k):
        raise OSError("không mở được")

    m = WindowsDNSManager(
        hosts_path=tmp_path / "hosts", runner=lambda *a, **k: SimpleNamespace(returncode=0, stderr=""),
        spawner=spawn, platform="win32", register_atexit=False,
    )
    assert m.enable() is True
