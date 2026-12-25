"""Mã hóa AES-256-GCM cho bí mật cục bộ của Agent; khóa được bọc bằng DPAPI trên Windows (F5)."""
import base64
import os
import sys
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "enc1:"
_DPAPI_LOCAL_MACHINE = 0x4   # service (SYSTEM) và quản trị viên cùng máy đều mở được; ACL thư mục chặn tài khoản trẻ


def _wrap(raw: bytes) -> bytes:
    if sys.platform != "win32":
        return raw
    import win32crypt

    return win32crypt.CryptProtectData(raw, "OGK-Agent", None, None, None, _DPAPI_LOCAL_MACHINE)


def _unwrap(blob: bytes) -> bytes:
    if sys.platform != "win32":
        return blob
    import win32crypt

    return win32crypt.CryptUnprotectData(blob, None, None, None, _DPAPI_LOCAL_MACHINE)[1]


class SecretBox:
    def __init__(self, key_path: str | Path):
        self.key_path = Path(key_path)
        self._key: bytes | None = None

    def _load_key(self, create: bool) -> bytes | None:
        if self._key is None:
            if self.key_path.exists():
                self._key = _unwrap(self.key_path.read_bytes())
            elif create:
                key = AESGCM.generate_key(bit_length=256)
                fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(_wrap(key))
                self._key = key
        return self._key

    def encrypt(self, text: str) -> str:
        nonce = os.urandom(12)
        ct = AESGCM(self._load_key(create=True)).encrypt(nonce, text.encode("utf-8"), None)
        return PREFIX + base64.b64encode(nonce + ct).decode("ascii")

    def decrypt(self, value: str) -> str:
        """Trả chuỗi gốc; chuỗi chưa mã hóa (bản cũ) giữ nguyên; sai khóa hoặc bị sửa thì trả rỗng để ghép đôi lại."""
        if not value.startswith(PREFIX):
            return value
        try:
            raw = base64.b64decode(value[len(PREFIX):])
            key = self._load_key(create=False)
            return AESGCM(key).decrypt(raw[:12], raw[12:], None).decode("utf-8") if key else ""
        except Exception as e:
            if not isinstance(e, InvalidTag):
                print(f"[OGK] Không giải mã được bí mật cục bộ ({type(e).__name__}).", file=sys.stderr)
            return ""
