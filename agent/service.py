"""Windows Service (LocalSystem) và chế độ --console cho OGK-Agent."""
import argparse
import asyncio
import datetime as dt
import json
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .app_controller import AppController
from .config import DEFAULT_DATA_DIR, DEFAULT_SERVER_URL, LOCAL_IPC_PORT
from .dns_proxy import DNSProxyServer, make_event_id
from .local_store import LocalStore
from .net_client import AgentNetClient
from .screen_time import ScreenTimeTracker


class AgentRunner:
    def __init__(
        self,
        server_url: str = DEFAULT_SERVER_URL,
        data_dir=DEFAULT_DATA_DIR,
        dns_port: int = 53,
        ipc_port: int = LOCAL_IPC_PORT,
    ):
        self.store = LocalStore(data_dir / "agent.db")
        self.net = AgentNetClient(server_url, self.store)
        self.apps = AppController()
        self.tracker = ScreenTimeTracker()
        self.ipc_token = self.store.get_kv("ipc_token") or secrets.token_hex(16)
        self.store.set_kv("ipc_token", self.ipc_token)
        self.locked = False
        self.extra_min = 0
        self.pending_acks: list[int] = []
        self.policy: dict = {"daily_limit_min": 120, "web": {}, "apps": [], "safesearch": True, "exempt": []}
        self.stop_event = threading.Event()
        self.dns = DNSProxyServer(
            get_policy=lambda: self.policy,
            on_event=self._on_dns_event,
            listen_port=dns_port,
        )
        self.ipc_port = ipc_port
        self._ipc_srv: ThreadingHTTPServer | None = None

    def _on_dns_event(self, ev_type: str, subject: str, _detail: str):
        self.store.enqueue_event(make_event_id(), ev_type, subject=subject, policy_id=self.policy.get("version"))

    def _start_ipc(self):
        runner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_GET(self):
                if self.headers.get("X-IPC-Token") != runner.ipc_token:
                    self.send_response(403)
                    self.end_headers()
                    return
                if self.path == "/status":
                    body = json.dumps({
                        "used_min": int(runner.tracker.used_today_sec // 60),
                        "daily_limit_min": runner.policy.get("daily_limit_min", 0) + runner.extra_min,
                        "locked": runner.locked,
                        "policy_version": runner.policy.get("version", 0),
                        "queued": len(runner.store.peek_events(200)),
                    }).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)

            def do_POST(self):
                if self.headers.get("X-IPC-Token") != runner.ipc_token:
                    self.send_response(403)
                    self.end_headers()
                    return
                ln = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(ln) or b"{}")
                if self.path == "/request":
                    runner.net.send_request(
                        data.get("kind", "more_time"),
                        data.get("reason", ""),
                        subject=data.get("subject", ""),
                        minutes=int(data.get("minutes", 0)),
                    )
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"ok":true}')

        self._ipc_srv = ThreadingHTTPServer(("127.0.0.1", self.ipc_port), Handler)
        threading.Thread(target=self._ipc_srv.serve_forever, daemon=True).start()

    def _apply_command(self, cmd: dict):
        cid = cmd.get("cmd_id")
        ctype = cmd.get("type")
        if ctype == "lock":
            self.locked = True
        elif ctype == "unlock":
            self.locked = False
        elif ctype == "add_time":
            self.extra_min += int(cmd.get("minutes", 0))
        elif ctype == "wipe_local":
            self.store.wipe_local()
        if cid is not None:
            self.pending_acks.append(int(cid))

    def _ws_thread(self):
        import websockets

        async def run_ws():
            ws_url = self.net.server_url.replace("http://", "ws://").replace("https://", "wss://") + "/ws/device"
            while not self.stop_event.is_set():
                tok = self.store.get_kv("access_token")
                if not tok:
                    await asyncio.sleep(5)
                    continue
                try:
                    async with websockets.connect(ws_url, additional_headers={"Authorization": f"Bearer {tok}"}) as ws:
                        while not self.stop_event.is_set():
                            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
                            self._apply_command(msg)
                            if "cmd_id" in msg:
                                await ws.send(json.dumps({"ack": msg["cmd_id"]}))
                except Exception:
                    await asyncio.sleep(3)

        asyncio.run(run_ws())

    def run_forever(self):
        pol, _ = self.net.get_effective_policy()
        if pol:
            self.policy = pol
        self._start_ipc()
        try:
            self.dns.start()
        except OSError as e:
            print(f"[DNS] Không bind được cổng {self.dns.listen_port}: {e}")
        threading.Thread(target=self._ws_thread, daemon=True).start()

        last_hb = 0.0
        while not self.stop_event.is_set():
            evs = self.tracker.tick(self.locked, self.policy.get("daily_limit_min", 0), self.extra_min)
            for etype, subj in evs:
                if etype == "locked":
                    self.locked = True
                self.store.enqueue_event(make_event_id(), etype, subject=subj, policy_id=self.policy.get("version"))

            self.apps.enforce_once(
                self.policy,
                locked=self.locked,
                used_today_min=int(self.tracker.used_today_sec // 60),
                now_local=dt.datetime.now(),
                on_block=lambda app, reason: self.store.enqueue_event(
                    make_event_id(), "blocked_app", subject=app["exe"], policy_id=self.policy.get("version")
                ),
            )

            now_m = time.monotonic()
            if now_m - last_hb >= 60.0:
                last_hb = now_m
                hb = self.net.heartbeat(
                    self.policy.get("version", 0),
                    int(self.tracker.used_today_sec),
                    "LOCKED" if self.locked else "ALLOWED",
                    self.pending_acks,
                )
                if hb:
                    self.pending_acks.clear()
                    if self.tracker.check_server_drift(hb.get("server_time", "")):
                        self.store.enqueue_event(make_event_id(), "clock_anomaly", subject="server_drift")
                    if hb.get("latest_policy_version", 0) > self.policy.get("version", 0):
                        if new_pol := self.net.fetch_and_verify_policy():
                            self.policy = new_pol
                    for cmd in hb.get("commands", []):
                        self._apply_command(cmd)
                    self.net.flush_events()

            time.sleep(2.0)

    def stop(self):
        self.stop_event.set()
        self.dns.stop()
        if self._ipc_srv:
            self._ipc_srv.shutdown()
        self.store.close()


def main():
    p = argparse.ArgumentParser(description="OGK-Agent (Windows Service / Console)")
    p.add_argument("--console", action="store_true", help="Chạy trực tiếp trên terminal để demo/test")
    p.add_argument("--enroll", help="Ghép đôi thiết bị bằng mã 8 ký tự rồi thoát")
    p.add_argument("--server", default=DEFAULT_SERVER_URL)
    p.add_argument("--dns-port", type=int, default=53)
    args = p.parse_args()

    if args.enroll:
        store = LocalStore(DEFAULT_DATA_DIR / "agent.db")
        net = AgentNetClient(args.server, store)
        res = net.enroll(args.enroll, fingerprint=f"win-{sys.platform}")
        print("Ghép đôi thành công:", res["child_name"], "device_id=", res["device_id"])
        return

    if args.console:
        r = AgentRunner(server_url=args.server, dns_port=args.dns_port)
        try:
            r.run_forever()
        except KeyboardInterrupt:
            r.stop()
        return

    # Chế độ Windows Service (pywin32)
    import win32event
    import win32service
    import win32serviceutil

    class OGKService(win32serviceutil.ServiceFramework):
        _svc_name_ = "OpenGuardKidsAgent"
        _svc_display_name_ = "OpenGuard Kids Agent"
        _svc_description_ = "Dịch vụ đồng hành và bảo vệ trẻ em OpenGuard Kids"

        def __init__(self, svc_args):
            super().__init__(svc_args)
            self.hWaitStop = win32event.CreateEvent(None, 0, 0, None)
            self.runner = AgentRunner()

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            self.runner.stop()
            win32event.SetEvent(self.hWaitStop)

        def SvcDoRun(self):
            self.runner.run_forever()

    win32serviceutil.HandleCommandLine(OGKService)


if __name__ == "__main__":
    main()
