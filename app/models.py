import os, datetime as dt
from sqlalchemy import create_engine, event, inspect, text, ForeignKey, Index, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from .crypto import EncryptedText

engine = create_engine(os.getenv("OGK_DB", "sqlite:///ogk.db"), connect_args={"check_same_thread": False})

@event.listens_for(engine, "connect")
def _pragma(conn, _):
    cur = conn.cursor(); cur.execute("PRAGMA journal_mode=WAL"); cur.execute("PRAGMA foreign_keys=ON"); cur.close()

SessionLocal = sessionmaker(engine, expire_on_commit=False)
def now(): return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
class Base(DeclarativeBase): pass

class Parent(Base):
    __tablename__ = "parents"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True)
    pw_hash: Mapped[str]
    role: Mapped[str] = mapped_column(String(10), default="parent", server_default="parent")   # parent | admin
    failed: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[dt.datetime | None]

class UserSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("parents.id"))
    csrf: Mapped[str]
    expires: Mapped[dt.datetime]

class Child(Base):
    __tablename__ = "children"
    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("parents.id"))
    name: Mapped[str] = mapped_column(EncryptedText)
    age: Mapped[int] = mapped_column(default=11)

class Device(Base):
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id"))
    name: Mapped[str]
    token_hash: Mapped[str] = mapped_column(index=True)
    refresh_hash: Mapped[str] = mapped_column(default="")
    token_expires: Mapped[dt.datetime | None]
    fp_hash: Mapped[str]
    revoked: Mapped[bool] = mapped_column(default=False)
    last_seen: Mapped[dt.datetime | None]

class EnrollCode(Base):
    __tablename__ = "enroll_codes"
    code_hash: Mapped[str] = mapped_column(primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id"))
    expires: Mapped[dt.datetime]
    used: Mapped[bool] = mapped_column(default=False)

class Policy(Base):
    __tablename__ = "policies"
    id: Mapped[int] = mapped_column(primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id"), index=True)
    version: Mapped[int]
    body: Mapped[str] = mapped_column(Text)
    sig: Mapped[str]
    created_at: Mapped[dt.datetime]

class Ev(Base):
    __tablename__ = "events"
    __table_args__ = (Index("ix_ev_child_ts", "child_id", "ts"),)
    event_id: Mapped[str] = mapped_column(primary_key=True)
    ts: Mapped[str]
    device_id: Mapped[int]
    child_id: Mapped[int]
    type: Mapped[str]
    subject: Mapped[str] = mapped_column(default="")
    duration_sec: Mapped[int] = mapped_column(default=0)
    policy_id: Mapped[int | None]

class Req(Base):
    __tablename__ = "requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    child_id: Mapped[int] = mapped_column(ForeignKey("children.id"), index=True)
    device_id: Mapped[int]
    kind: Mapped[str]
    subject: Mapped[str] = mapped_column(default="")
    reason: Mapped[str] = mapped_column(EncryptedText, default="")
    minutes: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(default="pending")
    created_at: Mapped[dt.datetime]
    answered_at: Mapped[dt.datetime | None]

class Command(Base):
    __tablename__ = "commands"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), index=True)
    type: Mapped[str]
    minutes: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(default="pending")
    created_at: Mapped[dt.datetime]

class Audit(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[dt.datetime]
    actor: Mapped[str]
    ip: Mapped[str]
    action: Mapped[str]
    target: Mapped[str] = mapped_column(index=True)
    old: Mapped[str | None] = mapped_column(EncryptedText)   # có thể chứa tên trẻ (sửa hồ sơ)
    new: Mapped[str | None] = mapped_column(EncryptedText)


def migrate():
    """Tạo bảng còn thiếu và bổ sung cột mới cho CSDL của phiên bản trước."""
    Base.metadata.create_all(engine)
    cols = {c["name"] for c in inspect(engine).get_columns("parents")}
    if "role" not in cols:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE parents ADD COLUMN role VARCHAR(10) NOT NULL DEFAULT 'parent'"))
