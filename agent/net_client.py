"""Giao tiếp mạng của OGK-Agent: enroll, refresh token, xác thực chữ ký Ed25519, heartbeat, events, WebSocket."""
import base64
import json
import datetime as dt
import re
import socket
import ssl
import sys
import threading
from urllib.parse import urlparse
import uuid
import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .config import FAIL_MODE_ON_EXPIRE, OFFLINE_EXPIRE_DAYS
from .local_store import LocalStore

_SAFE_SUBJ_RE = re.compile(r"[^A-Za-z0-9._-]+")


def enroll_error_message(e: httpx.HTTPError, server_url: str) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        if e.response.status_code == 400:
            return "Mã ghép đôi không hợp lệ, đã dùng hoặc đã quá hạn 10 phút."
        if e.response.status_code == 429:
            return "Thử quá nhiều lần, vui lòng đợi ít phút."
        return f"Lỗi từ máy chủ (HTTP {e.response.status_code})."
    return f"Không kết nối được tới máy chủ {server_url}. Hãy kiểm tra Server đã bật chưa."


def current_machine_fingerprint() -> str:
    """Định danh máy cục bộ để phát hiện agent.db bị chép từ thiết bị khác."""
    return f"{sys.platform}-{socket.gethostname()}-{uuid.getnode():012x}"


def canonical_json(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def verify_policy_signature(policy_body: dict, sig_b64: str, pubkey_b64: str) -> bool:
    try:
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(pubkey_b64))
        pub.verify(base64.b64decode(sig_b64), canonical_json(policy_body))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def is_offline_policy_expired(
    cached_at_iso: str | None, max_days: int = OFFLINE_EXPIRE_DAYS, now_iso: str | None = None
) -> bool:
    """`now_iso` là giờ UTC của đồng hồ tin cậy; bỏ trống thì dùng giờ hệ thống."""
    if not cached_at_iso:
        return True
    try:
        cached = dt.datetime.fromisoformat(cached_at_iso.replace("Z", ""))
        now = dt.datetime.fromisoformat(now_iso) if now_iso else dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        return (now - cached) > dt.timedelta(days=max_days)
    except ValueError:
        return True


CA_PIN_NAME = "server_ca.pem"
CA_PIN_HOST_KEY = "ca_pin_host"


def url_host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def pinned_ca_for(server_url: str, store: LocalStore):
    """Tệp CA đã ghim nếu nó thuộc về đúng máy chủ này; địa chỉ khác (ví dụ ts.net) dùng kho CA công khai."""
    ca_file = store.db_path.parent / CA_PIN_NAME
    if not server_url.startswith("https://") or not ca_file.exists():
        return None
    pin_host = store.get_kv(CA_PIN_HOST_KEY)
    if not pin_host:   # bản cũ chưa ghi tên máy chủ: CA thuộc về máy chủ https đang ghép đôi
        saved = store.get_kv("server_url")
        pin_host = url_host(saved if saved.startswith("https://") else server_url)
        store.set_kv(CA_PIN_HOST_KEY, pin_host)
    return ca_file if pin_host == url_host(server_url) else None


def pinned_ssl_context(ca_file) -> ssl.SSLContext:
    """TLS 1.2+ và chỉ tin đúng CA đã ghim, bỏ qua kho chứng chỉ của Windows (F5)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cafile=str(ca_file))
    return ctx


class AgentNetClient:
    def __init__(self, server_url: str, store: LocalStore, verify_tls: bool | ssl.SSLContext = True):
        self.server_url = server_url.rstrip("/")
        self.store = store
        if verify_tls is True and (ca_file := pinned_ca_for(self.server_url, store)):
            verify_tls = pinned_ssl_context(ca_file)
        self.verify_tls = verify_tls
        host = self.server_host
        is_local = host in ("127.0.0.1", "localhost", "::1")
        self.client = httpx.Client(
            base_url=self.server_url,
            timeout=10.0,
            verify=verify_tls,
            trust_env=not is_local,
        )
        self.auth_revoked: bool = False
        self._refresh_lock = threading.Lock()

    @property
    def server_host(self) -> str:
        return url_host(self.server_url)

    def _headers(self) -> dict[str, str]:
        tok = self.store.get_kv("access_token")
        return {"Authorization": f"Bearer {tok}"} if tok else {}

    def enroll(self, code: str, fingerprint: str, name: str = "Máy của bé") -> dict:
        r = self.client.post("/api/device/enroll", json={"code": code, "fingerprint": fingerprint, "name": name})
        r.raise_for_status()
        data = r.json()
        self.auth_revoked = False
        self.store.set_kv("device_id", str(data["device_id"]))
        self.store.set_kv("access_token", data["token"])
        self.store.set_kv("refresh_token", data.get("refresh_token", ""))
        self.store.set_kv("pubkey", data["pubkey"])
        self.store.set_kv("server_url", self.server_url)
        self.store.set_kv("child_name", str(data.get("child_name", "")))
        self.store.set_kv("fingerprint", fingerprint)
        self.store.set_kv("machine_fp", current_machine_fingerprint())
        return data

    def re_enroll(self, code: str) -> dict:
        """Ghép đôi lại khi agent đang chạy; giữ khóa để luồng khác không xoay token cũ xen vào giữa."""
        with self._refresh_lock:
            return self.enroll(code, fingerprint=current_machine_fingerprint(), name=socket.gethostname() or "Máy của bé")

    def refresh_access_token(self, stale_token: str | None = None) -> bool:
        """Xoay token. Nhiều luồng (WS, heartbeat, IPC) có thể cùng gặp 401: chỉ luồng đầu tiên xoay thật,
        luồng sau thấy token đã khác `stale_token` thì dùng luôn token mới."""
        with self._refresh_lock:
            if stale_token is not None and self.store.get_kv("access_token") != stale_token:
                return True
            return self._rotate_token()

    def _rotate_token(self) -> bool:
        rtok = self.store.get_kv("refresh_token")
        if not rtok:
            return False
        try:
            r = self.client.post("/api/device/refresh", json={"refresh_token": rtok})
        except httpx.RequestError:
            return False
        if r.status_code == 401:
            self.auth_revoked = True
            return False
        if r.status_code != 200:
            return False
        try:
            data = r.json()
            tok, new_rtok = data["token"], data["refresh_token"]
        except (ValueError, KeyError, TypeError):  # trang chờ của Wi-Fi công cộng/tunnel trả HTML 200
            return False
        self.auth_revoked = False
        self.store.set_kv("access_token", tok)
        self.store.set_kv("refresh_token", new_rtok)
        return True

    def _req(self, method: str, path: str, **kwargs) -> httpx.Response:
        used_tok = self.store.get_kv("access_token")
        r = self.client.request(method, path, headers=self._headers(), **kwargs)
        if r.status_code == 200:
            self.auth_revoked = False
        if r.status_code == 401:
            if self.refresh_access_token(stale_token=used_tok):
                r = self.client.request(method, path, headers=self._headers(), **kwargs)
                if r.status_code == 401:
                    self.auth_revoked = True
            elif not self.store.get_kv("refresh_token"):
                self.auth_revoked = True
        return r

    def check_session_status(self) -> str:
        """Kiểm tra phiên ghép đôi hiện tại với Server: trả về 'ok', 'revoked', hoặc 'offline'."""
        try:
            r = self._req("GET", "/api/device/policy")
        except httpx.RequestError:
            return "offline"
        if r.status_code == 401:
            return "revoked"
        if r.status_code == 200:
            try:
                data = r.json()
                pol = data["policy"]
                sig = data["sig"]
                pub = self.store.get_kv("pubkey") or data.get("pubkey", "")
                if not verify_policy_signature(pol, sig, pub):
                    return "revoked"
                self.store.save_policy(pol.get("version", 1), pol, sig)
                return "ok"
            except Exception:
                return "revoked"
        return "offline"

    def fetch_and_verify_policy(self) -> dict | None:
        r = self._req("GET", "/api/device/policy")
        if r.status_code != 200:
            return None
        data = r.json()
        pol = data["policy"]
        sig = data["sig"]
        pub = self.store.get_kv("pubkey") or data.get("pubkey", "")
        if not verify_policy_signature(pol, sig, pub):
            raise ValueError("Chữ ký Ed25519 của chính sách không hợp lệ — từ chối áp dụng!")
        self.store.save_policy(pol.get("version", 1), pol, sig)
        return pol

    def heartbeat(self, policy_version: int, used_today_sec: int, state: str, acks: list[int]) -> dict | None:
        try:
            r = self._req(
                "POST",
                "/api/device/heartbeat",
                json={"policy_version": policy_version, "used_today_sec": used_today_sec, "state": state, "acks": acks},
            )
            data = r.json() if r.status_code == 200 else None
            return data if isinstance(data, dict) else None
        except (httpx.RequestError, ValueError):
            return None

    def flush_events(self) -> int:
        total = 0
        while True:
            batch = self.store.peek_events(200)
            if not batch:
                break
            payload = []
            for ev in batch:
                raw_subj = str(ev.get("subject") or "")
                clean_subj = _SAFE_SUBJ_RE.sub("_", raw_subj)[:100]
                payload.append({**ev, "subject": clean_subj})
            try:
                r = self._req("POST", "/api/device/events", json={"events": payload})
            except httpx.RequestError:
                break
            if r.status_code != 200:
                break
            try:
                acked = r.json().get("acked", [])
            except (ValueError, AttributeError):
                break
            self.store.ack_events(acked)
            total += len(acked)
            if len(batch) < 200 or not acked:
                break
        return total

    def send_request_with_error(
        self, kind: str, reason: str, subject: str = "", minutes: int = 0
    ) -> tuple[dict | None, str]:
        try:
            r = self._req(
                "POST",
                "/api/device/requests",
                json={"kind": kind, "subject": subject, "reason": reason, "minutes": minutes},
            )
        except httpx.RequestError:
            return None, f"Không kết nối được tới máy chủ ({self.server_url})."
        if r.status_code == 200:
            return r.json(), ""
        if r.status_code == 401:
            return None, "Thiết bị chưa xác thực hoặc đã bị phụ huynh thu hồi."
        if r.status_code == 422:
            return None, "Tên miền hoặc tên file ứng dụng không hợp lệ (chỉ nhập tên miền như tiktok.com hoặc tên file như game.exe)."
        if r.status_code == 429:
            return None, "Em đã gửi quá nhiều yêu cầu (tối đa 10 yêu cầu/giờ), vui lòng thử lại sau."
        return None, f"Máy chủ từ chối yêu cầu (HTTP {r.status_code})."

    def send_request(self, kind: str, reason: str, subject: str = "", minutes: int = 0) -> dict | None:
        res, _err = self.send_request_with_error(kind, reason, subject=subject, minutes=minutes)
        return res

    def authorize_uninstall(self, email: str, password: str) -> tuple[str, str]:
        """Trả về (phiếu gỡ cài đặt, lỗi). Mật khẩu chỉ gửi tới máy chủ đã ghép đôi, không lưu trên máy."""
        try:
            r = self._req("POST", "/api/device/uninstall", json={"email": email, "password": password})
        except httpx.RequestError:
            return "", f"Không kết nối được tới máy chủ ({self.server_url})."
        if r.status_code == 200:
            return r.json()["ticket"], ""
        if r.status_code == 401:
            return "", "Thiết bị chưa ghép đôi hoặc đã bị thu hồi."
        if r.status_code == 403:
            return "", "Sai email hoặc mật khẩu phụ huynh."
        if r.status_code == 429:
            return "", "Nhập sai nhiều lần, vui lòng thử lại sau."
        return "", f"Máy chủ từ chối (HTTP {r.status_code})."

    def finish_uninstall(self, ticket: str) -> bool:
        try:
            return self.client.post("/api/device/uninstall/done", json={"ticket": ticket}).status_code == 200
        except httpx.RequestError:
            return False

    def get_my_report(self) -> dict | None:
        try:
            r = self._req("GET", "/api/device/me/report")
            return r.json() if r.status_code == 200 else None
        except Exception:
            return None

    def get_my_audit(self) -> list[dict] | None:
        try:
            r = self._req("GET", "/api/device/me/audit")
            return r.json() if r.status_code == 200 else None
        except Exception:
            return None

    def get_my_requests(self) -> list[dict] | None:
        try:
            r = self._req("GET", "/api/device/me/requests")
            return r.json() if r.status_code == 200 else None
        except Exception:
            return None

    def get_effective_policy(self) -> tuple[dict | None, str]:
        """Trả về (policy, status) khi xét chế độ offline hết hạn (fail-open / fail-closed)."""
        pol, sig, cached_at = self.store.load_policy()
        if not pol:
            return None, "no_policy"
        if not verify_policy_signature(pol, sig or "", self.store.get_kv("pubkey")):
            return None, "bad_signature"   # tệp agent.db bị sửa: không dùng, chờ tải lại từ máy chủ
        if is_offline_policy_expired(cached_at, now_iso=self.store.utc_now()):
            return (None, "expired_fail_open") if FAIL_MODE_ON_EXPIRE == "fail-open" else (pol, "expired_fail_closed")
        return pol, "ok"
