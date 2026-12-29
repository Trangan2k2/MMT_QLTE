"""Mã hóa AES-256-GCM cho trường nhạy cảm trong CSDL (F5): tên trẻ, lời nhắn của trẻ, giá trị cũ và mới trong nhật ký."""
import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.types import Text, TypeDecorator

PREFIX = "enc1:"


def _load_key() -> bytes:
    """Khóa lấy từ biến môi trường OGK_DATA_KEY; máy phát triển chưa đặt biến thì tự sinh tệp ngoài Git."""
    if env := os.getenv("OGK_DATA_KEY", "").strip():
        key = base64.b64decode(env)
        if len(key) != 32:
            raise RuntimeError("OGK_DATA_KEY phải là 32 byte mã hóa base64")
        return key
    path = os.getenv("OGK_DATA_KEY_FILE", "ogk_data.key")
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(base64.b64encode(AESGCM.generate_key(bit_length=256)).decode())
    with open(path) as f:
        return base64.b64decode(f.read())


_AES = AESGCM(_load_key())


class EncryptedText(TypeDecorator):
    """Cột tự mã hóa khi ghi và giải mã khi đọc. Giá trị cũ chưa mã hóa vẫn đọc được."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if not value:
            return value
        nonce = os.urandom(12)
        return PREFIX + base64.b64encode(nonce + _AES.encrypt(nonce, value.encode("utf-8"), None)).decode("ascii")

    def process_result_value(self, value, dialect):
        if not value or not value.startswith(PREFIX):
            return value
        raw = base64.b64decode(value[len(PREFIX):])
        return _AES.decrypt(raw[:12], raw[12:], None).decode("utf-8")
