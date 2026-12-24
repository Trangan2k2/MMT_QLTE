"""Giao tiếp mạng của OGK-Agent: enroll, refresh token, xác thực chữ ký Ed25519, heartbeat, events, WebSocket."""
import base64
import json
import datetime as dt
import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .config import FAIL_MODE_ON_EXPIRE, OFFLINE_EXPIRE_DAYS
from .local_store import LocalStore


def canonical_json(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def verify_policy_signature(policy_body: dict, sig_b64: str, pubkey_b64: str) -> bool:
    try:
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(pubkey_b64))
        pub.verify(base64.b64decode(sig_b64), canonical_json(policy_body))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def is_offline_policy_expired(cached_at_iso: str | None, max_days: int = OFFLINE_EXPIRE_DAYS) -> bool:
    if not cached_at_iso:
        return True
    try:
        cached = dt.datetime.fromisoformat(cached_at_iso.replace("Z", ""))
        return (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - cached) > dt.timedelta(days=max_days)
    except ValueError:
        return True


class AgentNetClient:
    def __init__(self, server_url: str, store: LocalStore, verify_tls: bool | str = True):
        self.server_url = server_url.rstrip("/")
        self.store = store
        self.verify_tls = verify_tls
        self.client = httpx.Client(base_url=self.server_url, timeout=10.0, verify=verify_tls)

    def _headers(self) -> dict[str, str]:
        tok = self.store.get_kv("access_token")
        return {"Authorization": f"Bearer {tok}"} if tok else {}

    def enroll(self, code: str, fingerprint: str, name: str = "Máy của bé") -> dict:
        r = self.client.post("/api/device/enroll", json={"code": code, "fingerprint": fingerprint, "name": name})
        r.raise_for_status()
        data = r.json()
        self.store.set_kv("device_id", str(data["device_id"]))
        self.store.set_kv("access_token", data["token"])
        self.store.set_kv("refresh_token", data.get("refresh_token", ""))
        self.store.set_kv("pubkey", data["pubkey"])
        self.store.set_kv("server_url", self.server_url)
        self.store.set_kv("child_name", str(data.get("child_name", "")))
        return data

    def refresh_access_token(self) -> bool:
        rtok = self.store.get_kv("refresh_token")
        if not rtok:
            return False
        try:
            r = self.client.post("/api/device/refresh", json={"refresh_token": rtok})
        except httpx.RequestError:
            return False
        if r.status_code != 200:
            return False
        data = r.json()
        self.store.set_kv("access_token", data["token"])
        self.store.set_kv("refresh_token", data["refresh_token"])
        return True

    def _req(self, method: str, path: str, **kwargs) -> httpx.Response:
        r = self.client.request(method, path, headers=self._headers(), **kwargs)
        if r.status_code == 401 and self.refresh_access_token():
            r = self.client.request(method, path, headers=self._headers(), **kwargs)
        return r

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
            return r.json() if r.status_code == 200 else None
        except httpx.RequestError:
            return None

    def flush_events(self) -> int:
        total = 0
        while True:
            batch = self.store.peek_events(200)
            if not batch:
                break
            try:
                r = self._req("POST", "/api/device/events", json={"events": batch})
            except httpx.RequestError:
                break
            if r.status_code != 200:
                break
            acked = r.json().get("acked", [])
            self.store.ack_events(acked)
            total += len(acked)
            if len(batch) < 200:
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

    def get_effective_policy(self) -> tuple[dict | None, str]:
        """Trả về (policy, status) khi xét chế độ offline hết hạn (fail-open / fail-closed)."""
        pol, _sig, cached_at = self.store.load_policy()
        if not pol:
            return None, "no_policy"
        if is_offline_policy_expired(cached_at):
            return (None, "expired_fail_open") if FAIL_MODE_ON_EXPIRE == "fail-open" else (pol, "expired_fail_closed")
        return pol, "ok"
