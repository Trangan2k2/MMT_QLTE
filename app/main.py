import os, re, csv, ipaddress, io, json, base64, hashlib, secrets, asyncio, datetime as dt
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit
from fastapi import FastAPI, Depends, Request, Form, HTTPException, WebSocket, WebSocketDisconnect, Header
from fastapi.responses import RedirectResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import select, delete, func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as ser
from .models import (migrate, SessionLocal, now, Parent, UserSession, Child, Device,
                     EnrollCode, Policy, Ev, Req, Command, Audit)

migrate()
TZ = dt.timedelta(hours=int(os.getenv("OGK_TZ_HOURS", "7")))   # múi giờ gia đình
DAYS = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
WEB_CATS = [("education", "Giáo dục & học liệu"), ("entertainment", "Giải trí"),
            ("social", "Mạng xã hội"), ("games", "Trò chơi"),
            ("inappropriate", "Không phù hợp lứa tuổi"), ("unclassified", "Chưa phân loại")]
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
EXE = re.compile(r"^[A-Za-z0-9._-]{1,60}$")
DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
PERMANENT_EXEMPT = {"edu.vn", "111.gov.vn", "moet.gov.vn", "chinhphu.vn", "bocongan.gov.vn", "moh.gov.vn"}
SUFFIX_2ND = {"com", "co", "edu", "gov", "org", "net", "ac"}   # com.vn, co.uk...: cả một vùng, không phải một trang
PROXY_NETS = [ipaddress.ip_network(n) for n in
              ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "::1/128", "fc00::/7")]
ALPHA = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

# ---------- tiện ích ----------
def _is_proxy_hop(h):
    try: a = ipaddress.ip_address(h)
    except ValueError: return False
    return any(a in n for n in PROXY_NETS if n.version == a.version)

def clean_domain(raw):
    """Chuẩn hóa thứ người dùng nhập (URL đầy đủ, www., hoa/thường) về tên miền; sai thì báo 422."""
    s = (raw or "").strip().lower()
    try: host = (urlsplit(s if "://" in s else "//" + s).hostname or "").strip(".").removeprefix("www.")
    except ValueError: host = ""
    try: host = host.encode("idna").decode() if host else ""
    except UnicodeError: host = ""
    if not DOMAIN_RE.match(host) or len(host) > 100:
        raise HTTPException(422, "Tên miền không hợp lệ (ví dụ đúng: example.com)")
    lab = host.split(".")
    if host not in PERMANENT_EXEMPT and len(lab) == 2 and len(lab[1]) == 2 and lab[0] in SUFFIX_2ND:
        raise HTTPException(422, f"«{host}» là đuôi chung của rất nhiều trang, hãy nhập tên miền cụ thể")
    return host

def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def ip(r):
    if os.getenv("OGK_SECURE") == "1" or os.getenv("OGK_TRUST_PROXY") == "1":
        # Proxy nối IP thật vào CUỐI chuỗi, phần đầu do client tự khai nên có thể bị giả mạo để né rate-limit.
        hops = [h.strip() for h in r.headers.get("x-forwarded-for", "").split(",") if h.strip()]
        for h in reversed(hops):
            if not _is_proxy_hop(h):
                return h
        if hops:
            return hops[-1]
    return r.client.host if r.client else "?"
def canon(d): return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

def hash_pw(pw, salt=None):
    salt = salt or os.urandom(16)
    return salt.hex() + ":" + hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1).hex()
def check_pw(pw, stored):
    return secrets.compare_digest(hash_pw(pw, bytes.fromhex(stored.split(":")[0])), stored)

def load_key():
    path = os.getenv("OGK_KEY", "ogk_ed25519.pem")
    if os.path.exists(path):
        return ser.load_pem_private_key(open(path, "rb").read(), None)
    k = Ed25519PrivateKey.generate()
    with open(path, "wb") as f:
        f.write(k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    os.chmod(path, 0o600)
    return k
KEY = load_key()
PUB = base64.b64encode(KEY.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)).decode()

PAUSE_MIN = 120   # F4: phụ huynh tạm nghỉ, dừng toàn bộ kiểm soát trong 2 giờ
_uninstall_tickets: dict[str, tuple[int, dt.datetime]] = {}   # hash phiếu gỡ cài đặt -> (thiết bị, hạn dùng)

_hits = defaultdict(list)
def rate(key, limit, window=60):
    t = dt.datetime.now().timestamp()
    h = [x for x in _hits[key] if t - x < window]
    if len(h) >= limit: raise HTTPException(429, "Quá nhiều yêu cầu, thử lại sau")
    _hits[key] = h + [t]

def audit(db, ipaddr, actor, action, target, old=None, new=None):
    db.add(Audit(ts=now(), actor=actor, ip=ipaddr, action=action, target=target, old=old, new=new))

def default_matrix():
    row = "0" * 12 + "1" * 30 + "0" * 6   # 06:00–21:00 (48 slot x 30 phút)
    return [row for _ in range(7)]

def default_policy(age):
    return {"daily_limit_min": 120,
            "weekday_limit_min": 120,
            "weekend_limit_min": 180,
            "schedule_matrix": default_matrix(),
            "groups": {"study": {"name": "Học tập", "days": "1111111", "start": "06:00", "end": "21:00", "limit_min": 0},
                       "fun": {"name": "Giải trí", "days": "1111111", "start": "06:00", "end": "21:00", "limit_min": 60},
                       "game": {"name": "Game", "days": "0000011", "start": "19:00", "end": "20:00", "limit_min": 60}},
            "apps": [], "app_mode": "blocklist",   # allowlist: chỉ chạy ứng dụng có trong danh sách
            "web": {"education": "allow", "entertainment": "limit",
                    "social": "block" if age < 12 else "limit", "games": "limit",
                    "inappropriate": "block", "unclassified": "limit" if age < 10 else "allow"},
            "eye_rest": age <= 11,
            "safesearch": True, "exempt": ["edu.vn", "111.gov.vn", "moet.gov.vn", "chinhphu.vn"],
            "custom_block": [], "owner_note": "Do phụ huynh đặt"}

def policy_daily_limit_min(pol: dict, day: dt.date | None = None) -> int:
    d = day or (now() + TZ).date()
    key = "weekend_limit_min" if d.weekday() >= 5 else "weekday_limit_min"
    return int(pol.get(key, pol.get("daily_limit_min", 0)))

def latest(db, cid):
    return db.scalar(select(Policy).where(Policy.child_id == cid).order_by(Policy.version.desc()).limit(1))

def issue(db, child, body, actor, ipaddr, action="policy_update"):
    old = latest(db, child.id)
    v = (old.version if old else 0) + 1
    body = {**body, "version": v, "child_id": child.id, "issued_at": now().isoformat() + "Z"}
    sig = base64.b64encode(KEY.sign(canon(body))).decode()
    text = json.dumps(body, ensure_ascii=False)
    db.add(Policy(child_id=child.id, version=v, body=text, sig=sig, created_at=now()))
    audit(db, ipaddr, actor, action, f"child:{child.id}", old.body if old else None, text)

def _short(v) -> str:
    if isinstance(v, bool): return "bật" if v else "tắt"
    return str(v) if v not in (None, "") else "trống"

FIELD_VI = {"weekday_limit_min": "Giới hạn ngày thường (phút)", "weekend_limit_min": "Giới hạn cuối tuần (phút)",
            "daily_limit_min": "Giới hạn mỗi ngày (phút)", "eye_rest": "Nhắc nghỉ mắt", "safesearch": "SafeSearch",
            "exempt": "Trang luôn cho phép", "custom_block": "Trang chặn thủ công", "owner_note": "Ghi chú", "name": "Tên", "age": "Tuổi"}
GROUP_VI = {"days": "ngày (T2–CN)", "start": "từ", "end": "đến", "limit_min": "số phút", "name": "tên"}
WEB_VI = {"block": "chặn", "limit": "hạn chế", "allow": "cho phép"}
MODE_VI = {"blocklist": "chặn theo danh sách", "allowlist": "chỉ cho phép ứng dụng trong danh sách"}

def _field_changes(k, a, b) -> list[str]:
    """Mô tả một mục luật đã đổi bằng tiếng Việt, kèm giá trị cũ và mới."""
    if k == "schedule_matrix":
        n = sum(x != y for r1, r2 in zip(a or [], b or []) for x, y in zip(r1, r2))
        return [f"Lịch tuần: đổi {n} ô 30 phút"]
    if k == "app_mode": return [f"Chế độ ứng dụng: {MODE_VI.get(a or 'blocklist', a)} → {MODE_VI.get(b, b)}"]
    if k == "web":
        names = dict(WEB_CATS)
        return [f"{names.get(c, c)}: {WEB_VI.get((a or {}).get(c), 'trống')} → {WEB_VI.get(v, v)}" for c, v in b.items() if (a or {}).get(c) != v]
    if k == "groups":
        return [f"Nhóm {g.get('name', gid)}, {GROUP_VI.get(f, f)}: {_short((a or {}).get(gid, {}).get(f))} → {_short(v)}"
                for gid, g in b.items() for f, v in g.items() if (a or {}).get(gid, {}).get(f) != v]
    if k == "apps":
        o, n = {x["exe"]: x for x in a or []}, {x["exe"]: x for x in b}
        out = [f"Thêm ứng dụng {x}" for x in n if x not in o] + [f"Xóa ứng dụng {x}" for x in o if x not in n]
        for x in n:
            if x in o and o[x] != n[x]:
                if o[x].get("enabled") != n[x].get("enabled"):
                    st = lambda e: "cho phép" if e.get("enabled") else "chặn"
                    out.append(f"{x}: {st(o[x])} → {st(n[x])}")
                else: out.append(f"Sửa ứng dụng {x}")
        return out
    if isinstance(b, list):
        o = a or []; lab = FIELD_VI.get(k, k)
        return [f"{lab}: thêm {x}" for x in b if x not in o] + [f"{lab}: bỏ {x}" for x in o if x not in b]
    return [f"{FIELD_VI.get(k, k)}: {_short(a)} → {_short(b)}"]

def changes(old, new):
    if not old: return ["tạo mới"]
    try:
        o, n = json.loads(old), json.loads(new)
        if isinstance(o, dict) and isinstance(n, dict):
            skip = {"version", "issued_at", "child_id"} | ({"daily_limit_min"} if "weekday_limit_min" in n else set())
            return [t for k in n if k not in skip and o.get(k) != n[k] for t in _field_changes(k, o.get(k), n[k])]
    except (ValueError, TypeError):
        pass
    return [f"{old} → {new}"] if new else [str(old)]

ACTION_VI = {
    "create_child": "Tạo hồ sơ", "policy_update": "Đổi luật", "profile_update": "Sửa hồ sơ", "data_wiped": "Xóa dữ liệu hoạt động",
    "enroll_code_created": "Tạo mã ghép đôi", "device_enrolled": "Ghép đôi máy", "device_renamed": "Đổi tên máy", "device_revoked": "Thu hồi máy",
    "command_lock": "Khóa máy", "command_unlock": "Mở khóa máy", "command_add_time": "Cộng thêm giờ", "command_sub_time": "Giảm giờ",
    "command_pause": "Tạm nghỉ 2 giờ: dừng toàn bộ kiểm soát", "command_resume": "Kết thúc tạm nghỉ",
    "request_approved": "Duyệt yêu cầu", "request_denied": "Từ chối yêu cầu", "uninstall_authorized": "Phụ huynh cho phép gỡ cài đặt",
    "uninstall_denied": "Thử gỡ cài đặt nhưng sai mật khẩu", "agent_uninstalled": "Đã gỡ cài đặt khỏi máy"}

def mins(t): h, m = t.split(":"); return int(h) * 60 + int(m)

def group_status(g, used, local):
    hm = local.strftime("%H:%M")
    if g["days"][local.weekday()] != "1" or not (g["start"] <= hm < g["end"]): return "Ngoài giờ", "off"
    if g["limit_min"] > 0:
        rem = g["limit_min"] - used
        return ("Hết giờ", "off") if rem <= 0 else (f"Còn {rem}p", "warn")
    return "Đang mở", "on"

def stats(db, cid, pol):
    exe = {a["exe"].lower(): a for a in pol["apps"]}
    today = (now() + TZ).date(); first = today - dt.timedelta(days=6)
    day, gtoday, gweek, apps, domains = Counter(), Counter(), Counter(), Counter(), Counter()
    scr_by_day_dev: dict[tuple[dt.date, int], int] = {}
    blocked_apps, blocked_domains = 0, 0
    since = (now() - dt.timedelta(days=8)).isoformat()
    for e in db.scalars(select(Ev).where(Ev.child_id == cid, Ev.ts >= since)):
        d = (dt.datetime.fromisoformat(e.ts) + TZ).date()
        if d < first: continue
        if e.type == "app_stop":
            a = exe.get(e.subject.lower()); g = a["group"] if a else "other"
            day[d] += e.duration_sec; gweek[g] += e.duration_sec
            apps[(a["name"] if a else e.subject, g)] += e.duration_sec
            if d == today: gtoday[g] += e.duration_sec
        elif e.type == "screen_time":
            key = (d, e.device_id)
            scr_by_day_dev[key] = max(scr_by_day_dev.get(key, 0), int(e.duration_sec or 0))
        elif e.type == "domain_query" and e.subject:
            domains[e.subject.lower()] += 1
        elif e.type == "blocked_app":
            blocked_apps += 1
        elif e.type == "blocked_domain":
            blocked_domains += 1
    scr_day = Counter()
    for (d_key, _did), sec in scr_by_day_dev.items():
        scr_day[d_key] += sec
    days = [first + dt.timedelta(days=i) for i in range(7)]
    eff_day = {d: max(day[d], scr_day[d]) for d in days}
    mx = max([eff_day[d] for d in days] + [1]); tot = max(sum(gweek.values()), 1)
    used_today_sec = max(sum(gtoday.values()), scr_day[today])
    return dict(
        used_today=used_today_sec // 60, group_today={g: v // 60 for g, v in gtoday.items()},
        week=[dict(label=DAYS[d.weekday()], min=eff_day[d] // 60, pct=max(round(eff_day[d] * 100 / mx), 3),
                   weekend=d.weekday() >= 5) for d in days],
        top=[dict(name=n, group=g, min=v // 60) for (n, g), v in apps.most_common(10)],
        top_domains=[dict(domain=dom, count=cnt) for dom, cnt in domains.most_common(10)],
        blocked_apps=blocked_apps, blocked_domains=blocked_domains,
        share=[dict(group=g, pct=round(v * 100 / tot)) for g, v in gweek.most_common()])

def groups_view(pol, st):
    local = now() + TZ; gs = []
    for k, g in pol["groups"].items():
        used = st["group_today"].get(k, 0); label, cls = group_status(g, used, local)
        on_today = g["days"][local.weekday()] == "1"
        gs.append(dict(id=k, **g, used=used, label=label, cls=cls, s=mins(g["start"]) / 14.4,
                       w=(mins(g["end"]) - mins(g["start"])) / 14.4 if on_today else 0))
    return gs, (local.hour * 60 + local.minute) / 14.4

ACCESS_TTL = dt.timedelta(minutes=15)   # hạn của access token, dùng chung cho agent và trang /kid

def make_device(db, request, code, name, fp):
    ec = db.get(EnrollCode, sha(code.strip().upper()))
    if not ec or ec.used or ec.expires < now(): raise HTTPException(400, "Mã không hợp lệ hoặc đã hết hạn")
    ec.used = True; tok = secrets.token_urlsafe(32); rtok = secrets.token_urlsafe(32)
    d = Device(child_id=ec.child_id, name=name, token_hash=sha(tok), refresh_hash=sha(rtok),
               token_expires=now() + ACCESS_TTL, fp_hash=sha(fp)); db.add(d); db.flush()
    audit(db, ip(request), f"device:{d.id}", "device_enrolled", f"child:{ec.child_id}"); db.commit()
    return d, tok, rtok

ReqKind = Literal["more_time", "unlock", "open_app", "unblock_domain"]
def req_label(r) -> str:
    if r.kind == "more_time": return f"Xin thêm {r.minutes} phút"
    if r.kind == "unlock": return "Xin mở khóa máy" + (" ngoài khung giờ (đến hết khung 30 phút hiện tại)" if r.subject == "schedule" else "")
    return ("Xin mở trang " if r.kind == "unblock_domain" else "Xin mở ") + r.subject

templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))
templates.env.filters["hm"] = lambda m: f"{m // 60}g {m % 60:02d}p" if m >= 60 else f"{m}p"
templates.env.filters["req_label"] = req_label
templates.env.filters["action_vi"] = lambda a: ACTION_VI.get(a, a)
def can_register(): return os.getenv("OGK_REGISTER", "open") != "closed"
def page(request, name, status=200, **ctx):
    ctx["csrf"] = getattr(request.state, "csrf", "")
    ctx["can_register"] = can_register()
    return templates.TemplateResponse(request, name, ctx, status_code=status)

def get_db():
    with SessionLocal() as db: yield db

def parent_of(request: Request, db=Depends(get_db)):
    tok = request.cookies.get("ogk_session")
    s = db.get(UserSession, sha(tok)) if tok else None
    if not s or s.expires < now(): raise HTTPException(303, headers={"Location": "/login"})
    request.state.csrf = s.csrf
    return db.get(Parent, s.parent_id)

def admin_of(p=Depends(parent_of)):   # vai trò admin: chỉ vận hành hệ thống, không xem được dữ liệu của trẻ
    if p.role != "admin": raise HTTPException(404)
    return p

async def verify_csrf(request: Request, p=Depends(parent_of)):
    form = await request.form()
    if not secrets.compare_digest(str(form.get("csrf", "")), request.state.csrf):
        raise HTTPException(403, "CSRF token không hợp lệ")

def own_child(db, p, cid):   # chống IDOR: luôn lọc theo parent_id ở tầng truy vấn
    c = db.scalar(select(Child).where(Child.id == cid, Child.parent_id == p.id))
    if not c: raise HTTPException(404)
    return c

@asynccontextmanager
async def lifespan(_):
    async def purge():
        while True:   # giữ dữ liệu tối đa 90 ngày
            with SessionLocal() as db:
                db.execute(delete(Ev).where(Ev.ts < (now() - dt.timedelta(days=90)).isoformat())); db.commit()
            await asyncio.sleep(6 * 3600)
    t = asyncio.create_task(purge()); yield; t.cancel()

app = FastAPI(lifespan=lifespan, title="Người Bạn Đồng Hành")

@app.get("/healthz")
def healthz(): return {"status": "ok"}

# ---------- đăng nhập ----------
@app.get("/")
def root(): return RedirectResponse("/dashboard", 303)

@app.get("/login")
def login_form(request: Request): return page(request, "login.html")

def start_session(db, p):
    tok = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=sha(tok), parent_id=p.id, csrf=secrets.token_hex(16),
                       expires=now() + dt.timedelta(hours=12))); db.commit()
    r = RedirectResponse("/dashboard", 303)
    r.set_cookie("ogk_session", tok, httponly=True, samesite="lax", secure=os.getenv("OGK_SECURE") == "1", max_age=43200)
    return r

@app.post("/register")
def register(request: Request, email: str = Form(...), password: str = Form(...), db=Depends(get_db)):
    if not can_register():
        return page(request, "login.html", 403, error="Máy chủ này không mở đăng ký tài khoản mới")
    rate("reg:" + ip(request), 5, 3600)
    email = email.lower().strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(password) < 10:
        return page(request, "login.html", 400, error="Email chưa đúng hoặc mật khẩu ngắn hơn 10 ký tự")
    if db.scalar(select(Parent).where(Parent.email == email)):
        return page(request, "login.html", 400, error="Email này đã đăng ký")
    p = Parent(email=email, pw_hash=hash_pw(password)); db.add(p); db.flush()
    audit(db, ip(request), f"parent:{p.id}", "register", f"parent:{p.id}"); db.commit()
    return start_session(db, p)

def verify_parent_password(db, p, password) -> int:
    """200 đúng, 401 sai, 429 đang khóa tạm. Dùng chung cho đăng nhập và gỡ cài đặt để chung bộ đếm 5 lần sai."""
    if p and p.locked_until and p.locked_until > now(): return 429
    if not p or not check_pw(password, p.pw_hash):
        if p:
            p.failed += 1
            if p.failed >= 5: p.locked_until, p.failed = now() + dt.timedelta(minutes=15), 0
            db.commit()
        return 401
    p.failed = 0; db.commit()
    return 200

@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...), db=Depends(get_db)):
    rate("login:" + ip(request), 10)
    p = db.scalar(select(Parent).where(Parent.email == email.lower().strip()))
    status = verify_parent_password(db, p, password)
    if status == 429:
        return page(request, "login.html", 429, error="Tài khoản tạm khóa 15 phút do nhập sai nhiều lần")
    if status != 200:
        return page(request, "login.html", 401, error="Sai email hoặc mật khẩu")
    return start_session(db, p)

@app.post("/logout")
def logout(request: Request, p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    db.execute(delete(UserSession).where(UserSession.token_hash == sha(request.cookies["ogk_session"]))); db.commit()
    r = RedirectResponse("/login", 303); r.delete_cookie("ogk_session"); return r

# ---------- quản trị hệ thống ----------
@app.get("/admin")
def admin_page(request: Request, p=Depends(admin_of), db=Depends(get_db)):
    count = lambda m: db.scalar(select(func.count()).select_from(m))
    devs = db.scalars(select(Device).where(Device.revoked == False)).all()  # noqa: E712
    locked = db.scalars(select(Parent).where(Parent.locked_until > now())).all()
    return page(request, "admin.html", parent=p, locked=locked, tz=TZ, stats=[
        ("Tài khoản", count(Parent)), ("Hồ sơ trẻ", count(Child)), ("Thiết bị đang ghép", len(devs)),
        ("Thiết bị trực tuyến", sum(is_device_online(d) for d in devs)), ("Sự kiện đang lưu", count(Ev)),
        ("Dòng nhật ký kiểm toán", count(Audit))])

@app.post("/admin/unlock/{pid}")
def admin_unlock(pid: int, request: Request, p=Depends(admin_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    u = db.get(Parent, pid)
    if not u: raise HTTPException(404)
    u.locked_until, u.failed = None, 0
    audit(db, ip(request), f"admin:{p.id}", "account_unlocked", f"parent:{u.id}"); db.commit()
    return RedirectResponse("/admin", 303)

# ---------- dashboard phụ huynh ----------
@app.get("/dashboard")
def dashboard(request: Request, p=Depends(parent_of), db=Depends(get_db)):
    if p.role == "admin": return RedirectResponse("/admin", 303)
    kids = db.scalars(select(Child).where(Child.parent_id == p.id)).all()
    if len(kids) == 1: return RedirectResponse(f"/children/{kids[0].id}", 303)
    return page(request, "dashboard.html", kids=kids, parent=p)

@app.post("/children")
def add_child(request: Request, name: str = Form(...), age: int = Form(...), p=Depends(parent_of),
              ok=Depends(verify_csrf), db=Depends(get_db)):
    c = Child(parent_id=p.id, name=name.strip()[:40] or "Bé", age=min(max(age, 3), 17)); db.add(c); db.flush()
    issue(db, c, default_policy(c.age), f"parent:{p.id}", ip(request), "create_child"); db.commit()
    return RedirectResponse(f"/children/{c.id}", 303)

@app.get("/children/{cid}")
def child_page(cid: int, request: Request, tab: str = "overview", code: str = "", paired: str = "", p=Depends(parent_of), db=Depends(get_db)):
    c = own_child(db, p, cid)
    paired = paired.strip()[:60]
    if code:
        ec = db.get(EnrollCode, sha(code.strip().upper()))
        if not ec or ec.child_id != cid or ec.used or ec.expires <= now():
            code = ""
        else:
            code = code.strip().upper()
    pol = json.loads(latest(db, cid).body); st = stats(db, cid, pol)
    gs, nowpct = groups_view(pol, st)
    devs_raw = db.scalars(select(Device).where(Device.child_id == cid, Device.revoked == False)).all()  # noqa: E712
    devs = [dict(id=d.id, name=d.name, online=is_device_online(d), last_seen=d.last_seen + TZ if d.last_seen else None)
            for d in devs_raw]
    online = any(d["online"] for d in devs)
    reqs = db.scalars(select(Req).where(Req.child_id == cid).order_by(Req.id.desc()).limit(30)).all()
    since_7d = (now() - dt.timedelta(days=7)).isoformat()
    anomalies = [
        dict(event_id=e.event_id, type=e.type, subject=e.subject, ts=dt.datetime.fromisoformat(e.ts) + TZ)
        for e in db.scalars(
            select(Ev).where(Ev.child_id == cid, Ev.ts >= since_7d, Ev.type.in_(["clock_anomaly", "agent_stopped"]))
            .order_by(Ev.ts.desc()).limit(10)
        )
    ]
    log = [dict(ts=a.ts + TZ, actor=a.actor, action=a.action, what=changes(a.old, a.new) if a.new else [])
           for a in db.scalars(select(Audit).where(Audit.target == f"child:{cid}").order_by(Audit.id.desc()).limit(15))]
    today_date = (now() + TZ).date()
    is_weekend = today_date.weekday() >= 5
    today_base_limit = policy_daily_limit_min(pol, today_date)
    extra_today_min = child_extra_today(db, cid)
    effective_limit_today = max(0, today_base_limit + extra_today_min) if today_base_limit > 0 else 0
    pause_left = max((pause_left_min(db, d.id) for d in devs_raw), default=0)
    return page(request, "child.html", c=c, pause_left=pause_left, kids=db.scalars(select(Child).where(Child.parent_id == p.id)).all(),
                tab=tab, pol=pol, st=st, gs=gs, nowpct=nowpct, devs=devs, online=online, reqs=reqs,
                pending=sum(r.status == "pending" for r in reqs), anomalies=anomalies, log=log, code=code, paired=paired,
                today_base_limit=today_base_limit, extra_today_min=extra_today_min,
                effective_limit_today=effective_limit_today, is_weekend=is_weekend,
                WEB_CATS=WEB_CATS, DAYS=DAYS, tz=TZ, parent=p,
                server_url=(os.getenv("OGK_PUBLIC_URL") or str(request.base_url)).rstrip("/"))

@app.get("/children/{cid}/live")
def child_live(cid: int, code: str = "", p=Depends(parent_of), db=Depends(get_db)):
    own_child(db, p, cid)
    code_used = False
    if code:
        ec = db.get(EnrollCode, sha(code.strip().upper()))
        code_used = bool(ec and ec.child_id == cid and ec.used)
    devs = db.scalars(select(Device).where(Device.child_id == cid, Device.revoked == False)).all()  # noqa: E712
    pending_reqs = db.scalars(select(Req).where(Req.child_id == cid, Req.status == "pending").order_by(Req.id.desc())).all()
    latest_req = (
        {"id": pending_reqs[0].id, "label": req_label(pending_reqs[0]), "kind": pending_reqs[0].kind, "subject": pending_reqs[0].subject,
         "minutes": pending_reqs[0].minutes, "reason": pending_reqs[0].reason}
        if pending_reqs else None
    )
    since_24h = (now() - dt.timedelta(hours=24)).isoformat()
    anoms = db.scalars(
        select(Ev).where(Ev.child_id == cid, Ev.ts >= since_24h, Ev.type.in_(["clock_anomaly", "agent_stopped"]))
        .order_by(Ev.ts.desc()).limit(10)
    ).all()
    latest_anom = (
        {"event_id": anoms[0].event_id, "type": anoms[0].type, "subject": anoms[0].subject, "ts": anoms[0].ts}
        if anoms else None
    )
    return {
        "pending": len(pending_reqs),
        "latest_request": latest_req,
        "online": any(is_device_online(d) for d in devs),
        "device_count": len(devs),
        "latest_device": devs[-1].name if devs else "",
        "code_used": code_used,
        "anomalies": len(anoms),
        "latest_anomaly": latest_anom,
    }

live: dict[int, WebSocket] = {}   # thiết bị đang giữ kết nối WebSocket

def is_device_online(d: Device) -> bool:
    return d.id in live or bool(d.last_seen and now() - d.last_seen < dt.timedelta(minutes=3))

def _csv_safe(val) -> str:
    s = str(val)
    return "'" + s if s and s[0] in ("=", "+", "-", "@", "\t", "\r") else s

async def push_device_ws(did: int, payload: dict):
    if ws := live.get(did):
        try: await ws.send_json(payload)
        except Exception:
            if live.get(did) is ws: live.pop(did, None)

async def notify_policy_ws(db, cid: int):
    v = latest(db, cid).version
    dids = [d.id for d in db.scalars(select(Device).where(Device.child_id == cid, Device.revoked == False))]  # noqa: E712
    for did in dids:
        await push_device_ws(did, {"type": "sync_policy", "version": v})

async def mutate(db, p, request, cid, tab, fn, action="policy_update"):
    c = own_child(db, p, cid); body = json.loads(latest(db, cid).body); fn(body)
    issue(db, c, body, f"parent:{p.id}", ip(request), action); db.commit()
    await notify_policy_ws(db, cid)
    return RedirectResponse(f"/children/{cid}?tab={tab}", 303)

@app.post("/children/{cid}/limit")
async def set_limit(cid: int, request: Request, daily: int | None = Form(None), weekday: int | None = Form(None),
                    weekend: int | None = Form(None), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    if weekday is not None or weekend is not None:
        def fn(b):
            wd = min(max(weekday if weekday is not None else int(b.get("weekday_limit_min", b.get("daily_limit_min", 0))), 0), 1440)
            we = min(max(weekend if weekend is not None else int(b.get("weekend_limit_min", b.get("daily_limit_min", 0))), 0), 1440)
            b.update(weekday_limit_min=wd, weekend_limit_min=we, daily_limit_min=wd)
        return await mutate(db, p, request, cid, "apps", fn)
    if daily is not None:
        dv = min(max(daily, 0), 1440)
        return await mutate(db, p, request, cid, "apps", lambda b: b.update(daily_limit_min=dv, weekday_limit_min=dv, weekend_limit_min=dv))
    raise HTTPException(422, "Thiếu giới hạn thời gian")

@app.post("/children/{cid}/eye-rest")
async def set_eye_rest(cid: int, request: Request, enabled: str = Form(""), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    return await mutate(db, p, request, cid, "apps", lambda b: b.update(eye_rest=bool(enabled)))

@app.post("/children/{cid}/groups")
async def set_group(cid: int, request: Request, p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    f = await request.form(); gid = str(f.get("gid", ""))
    start, end = str(f.get("start", "")), str(f.get("end", ""))
    if not (HHMM.match(start) and HHMM.match(end) and start < end): raise HTTPException(422, "Khung giờ chưa hợp lệ")
    days = "".join("1" if f.get(f"d{i}") else "0" for i in range(7))
    limit = min(max(int(f.get("limit") or 0), 0), 1440)
    def fn(b):
        if gid not in b["groups"]: raise HTTPException(404)
        b["groups"][gid].update(days=days, start=start, end=end, limit_min=limit)
    return await mutate(db, p, request, cid, "apps", fn)

@app.post("/children/{cid}/schedule")
async def set_schedule(cid: int, request: Request, p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    f = await request.form()
    matrix = []
    for d_idx in range(7):
        row = str(f.get(f"row_{d_idx}", "")).strip()
        if len(row) != 48 or not all(ch in ("0", "1") for ch in row):
            row = "".join("1" if f.get(f"s_{d_idx}_{s_idx}") else "0" for s_idx in range(48))
        matrix.append(row)
    return await mutate(db, p, request, cid, "apps", lambda b: b.update(schedule_matrix=matrix))

@app.get("/children/{cid}/report.csv")
def report_csv(cid: int, p=Depends(parent_of), db=Depends(get_db)):
    c = own_child(db, p, cid)
    pol = json.loads(latest(db, cid).body); st = stats(db, cid, pol)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Loai", "Ten", "Gia_tri"])
    for t in st["top"]:
        w.writerow(["App", _csv_safe(t["name"]), f"{t['min']}m"])
    for dm in st["top_domains"]:
        w.writerow(["Domain", _csv_safe(dm["domain"]), dm["count"]])
    w.writerow(["BlockedApps", "7d", st["blocked_apps"]])
    w.writerow(["BlockedDomains", "7d", st["blocked_domains"]])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="report_child_{c.id}.csv"'})

@app.post("/children/{cid}/apps/mode")
async def app_mode(cid: int, request: Request, mode: Literal["blocklist", "allowlist"] = Form(...), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    return await mutate(db, p, request, cid, "apps", lambda b: b.update(app_mode=mode))

@app.post("/children/{cid}/apps/toggle")
async def app_toggle(cid: int, request: Request, exe: str = Form(...), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    def fn(b):
        for a in b["apps"]:
            if a["exe"] == exe: a["enabled"] = not a["enabled"]
    return await mutate(db, p, request, cid, "apps", fn)

@app.post("/children/{cid}/apps/delete")
async def app_delete(cid: int, request: Request, exe: str = Form(...), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    def fn(b):
        b["apps"] = [a for a in b["apps"] if a["exe"].lower() != exe.lower()]
    return await mutate(db, p, request, cid, "apps", fn)

@app.post("/children/{cid}/apps/add")
async def app_add(cid: int, request: Request, name: str = Form(...), exe: str = Form(...), group: str = Form(...),
                  sha256: str = Form(""), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    sha256 = sha256.strip().lower()
    if not EXE.match(exe) or (sha256 and not re.match(r"^[0-9a-f]{64}$", sha256)): raise HTTPException(422, "Tên file hoặc mã hash chưa hợp lệ")
    def fn(b):
        if group not in b["groups"]: raise HTTPException(422)
        b["apps"] = [a for a in b["apps"] if a["exe"] != exe] + [dict(name=name.strip()[:40], exe=exe, sha256=sha256, group=group, enabled=True)]
    return await mutate(db, p, request, cid, "apps", fn)

@app.post("/children/{cid}/web")
async def set_web(cid: int, request: Request, p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    f = await request.form()
    def fn(b):
        for k, _ in WEB_CATS:
            if f.get("cat_" + k) in ("block", "limit", "allow"): b["web"][k] = f["cat_" + k]
        b["safesearch"] = bool(f.get("safesearch"))
    return await mutate(db, p, request, cid, "web", fn)

@app.post("/children/{cid}/web/domains/add")
async def web_domain_add(cid: int, request: Request, list_type: Literal["exempt", "custom_block"] = Form(...),
                         domain: str = Form(...), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    dom = clean_domain(domain)
    if list_type == "custom_block" and any(dom == ex or dom.endswith("." + ex) for ex in PERMANENT_EXEMPT):
        raise HTTPException(422, "Không thể chặn tên miền miễn chặn vĩnh viễn (NT6)")
    other = "custom_block" if list_type == "exempt" else "exempt"
    def fn(b):
        lst = b.setdefault(list_type, [])
        if dom not in lst: lst.append(dom)
        if other in b: b[other] = [x for x in b[other] if x.lower().strip(".") != dom]
    return await mutate(db, p, request, cid, "web", fn)

@app.post("/children/{cid}/web/domains/remove")
async def web_domain_remove(cid: int, request: Request, list_type: Literal["exempt", "custom_block"] = Form(...),
                            domain: str = Form(...), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    dom = domain.strip().lower().strip(".")
    def fn(b):
        b[list_type] = [x for x in b.get(list_type, []) if x.lower().strip(".") != dom]
    return await mutate(db, p, request, cid, "web", fn)

@app.post("/children/{cid}/devices/{did}/rename")
def device_rename(cid: int, did: int, request: Request, name: str = Form(...), p=Depends(parent_of),
                  ok=Depends(verify_csrf), db=Depends(get_db)):
    own_child(db, p, cid)
    d = db.scalar(select(Device).where(Device.id == did, Device.child_id == cid, Device.revoked == False))  # noqa: E712
    if not d: raise HTTPException(404)
    old_name = d.name
    d.name = name.strip()[:40] or d.name
    audit(db, ip(request), f"parent:{p.id}", "device_renamed", f"child:{cid}", old_name, d.name); db.commit()
    return RedirectResponse(f"/children/{cid}?tab=remote", 303)

@app.post("/children/{cid}/devices/{did}/revoke")
async def device_revoke(cid: int, did: int, request: Request, p=Depends(parent_of),
                        ok=Depends(verify_csrf), db=Depends(get_db)):
    own_child(db, p, cid)
    d = db.scalar(select(Device).where(Device.id == did, Device.child_id == cid, Device.revoked == False))  # noqa: E712
    if not d: raise HTTPException(404)
    d.revoked = True
    audit(db, ip(request), f"parent:{p.id}", "device_revoked", f"child:{cid}", d.name, "revoked"); db.commit()
    if ws := live.pop(did, None):
        try: await ws.close(code=4401)
        except Exception: pass
    return RedirectResponse(f"/children/{cid}?tab=remote", 303)

@app.post("/children/{cid}/profile")
def set_profile(cid: int, request: Request, name: str = Form(...), age: int = Form(...), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    c = own_child(db, p, cid)
    old = json.dumps({"name": c.name, "age": c.age}, ensure_ascii=False)
    c.name, c.age = name.strip()[:40] or c.name, min(max(age, 3), 17)
    audit(db, ip(request), f"parent:{p.id}", "profile_update", f"child:{cid}", old,
          json.dumps({"name": c.name, "age": c.age}, ensure_ascii=False)); db.commit()
    return RedirectResponse(f"/children/{cid}?tab=profile", 303)

@app.post("/children/{cid}/enroll")
def make_code(cid: int, request: Request, p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    own_child(db, p, cid); code = "".join(secrets.choice(ALPHA) for _ in range(8))
    db.add(EnrollCode(code_hash=sha(code), child_id=cid, expires=now() + dt.timedelta(minutes=10)))
    audit(db, ip(request), f"parent:{p.id}", "enroll_code_created", f"child:{cid}"); db.commit()
    return RedirectResponse(f"/children/{cid}?tab=profile&code={code}", 303)

@app.post("/children/{cid}/wipe")
async def wipe(cid: int, request: Request, p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    own_child(db, p, cid); sent = []
    n_ev, n_req = (db.scalar(select(func.count()).select_from(m).where(m.child_id == cid)) for m in (Ev, Req))
    db.execute(delete(Ev).where(Ev.child_id == cid)); db.execute(delete(Req).where(Req.child_id == cid))
    for d in db.scalars(select(Device).where(Device.child_id == cid)):
        cmd = Command(device_id=d.id, type="wipe_local", created_at=now()); db.add(cmd); db.flush()
        sent.append((d.id, cmd))
    audit(db, ip(request), f"parent:{p.id}", "data_wiped", f"child:{cid}",
          f"{n_ev} sự kiện, {n_req} yêu cầu", "0 sự kiện, 0 yêu cầu"); db.commit()
    for did, cmd in sent:
        await push_device_ws(did, {"cmd_id": cmd.id, "type": cmd.type, "minutes": cmd.minutes})
    return RedirectResponse(f"/children/{cid}?tab=profile", 303)

def command_view(db, did, ctype) -> str:
    """Trạng thái mà lệnh sẽ thay đổi, ghi trước và sau khi gửi lệnh vào nhật ký."""
    if ctype in ("add_time", "sub_time"): return f"giờ cộng thêm hôm nay {extra_today(db, did):+d} phút"
    if ctype in ("pause", "resume"): return f"tạm nghỉ còn {pause_left_min(db, did)} phút"
    return "đang khóa từ xa" if lock_state(db, did) else "không khóa từ xa"

@app.post("/children/{cid}/command")
async def command(cid: int, request: Request, type: Literal["lock", "unlock", "add_time", "sub_time", "pause", "resume"] = Form(...),
                  minutes: int = Form(15), p=Depends(parent_of), ok=Depends(verify_csrf), db=Depends(get_db)):
    own_child(db, p, cid); sent = []
    eff_min = min(max(minutes, 1), 240) if type in ("add_time", "sub_time") else PAUSE_MIN if type == "pause" else 0
    for d in db.scalars(select(Device).where(Device.child_id == cid, Device.revoked == False)):  # noqa: E712
        old = command_view(db, d.id, type)
        cmd = Command(device_id=d.id, type=type, minutes=eff_min, created_at=now()); db.add(cmd); db.flush()
        audit(db, ip(request), f"parent:{p.id}", f"command_{type}", f"child:{cid}", f"{d.name}: {old}", command_view(db, d.id, type)); sent.append((d.id, cmd))
    db.commit()
    for did, cmd in sent:
        await push_device_ws(did, {"cmd_id": cmd.id, "type": cmd.type, "minutes": cmd.minutes})
    return RedirectResponse(f"/children/{cid}?tab=remote", 303)

@app.post("/requests/{rid}/answer")
async def answer(rid: int, request: Request, decision: Literal["approve", "deny"] = Form(...), p=Depends(parent_of),
                 ok=Depends(verify_csrf), db=Depends(get_db)):
    r = db.get(Req, rid)
    if not r: raise HTTPException(404)
    c = own_child(db, p, r.child_id)
    dom = clean_domain(r.subject) if decision == "approve" and r.kind == "unblock_domain" and r.subject else ""
    before = {"pending": "đang chờ", "approved": "đã duyệt", "denied": "đã từ chối"}[r.status]
    if r.status == "pending":
        new_cmd = None; policy_changed = False
        r.status, r.answered_at = ("approved" if decision == "approve" else "denied"), now()
        extra_note = ""
        if decision == "approve" and r.kind == "more_time":
            extra0 = extra_today(db, r.device_id)
            new_cmd = Command(device_id=r.device_id, type="add_time", minutes=r.minutes or 15, created_at=now())
            db.add(new_cmd); db.flush()
            extra_note = f", giờ cộng thêm hôm nay {extra0:+d} → {extra_today(db, r.device_id):+d} phút"
        if decision == "approve" and r.kind == "unlock":   # cộng giờ không mở được máy do phụ huynh khóa hoặc ngoài khung giờ
            new_cmd = Command(device_id=r.device_id, type="unlock", minutes=0, created_at=now())
            db.add(new_cmd); db.flush()
        if decision == "approve" and r.kind == "open_app":
            body = json.loads(latest(db, c.id).body)
            for a in body["apps"]:
                if a["exe"].lower() == r.subject.lower(): a["enabled"] = True
            if body.get("app_mode") == "allowlist" and EXE.match(r.subject) and not any(a["exe"].lower() == r.subject.lower() for a in body["apps"]):
                body["apps"].append(dict(name=r.subject[:40], exe=r.subject, sha256="", group="study", enabled=True))
            issue(db, c, body, f"parent:{p.id}", ip(request), "policy_update"); policy_changed = True
        if dom:
            body = json.loads(latest(db, c.id).body)
            body["custom_block"] = [x for x in body.get("custom_block", []) if x.lower().strip(".").removeprefix("www.") != dom]
            exempt = body.setdefault("exempt", [])
            if dom not in exempt: exempt.append(dom)
            issue(db, c, body, f"parent:{p.id}", ip(request), "policy_update"); policy_changed = True
        if decision == "approve":
            pol_ver = latest(db, c.id).version
            subj = re.sub(r"[^A-Za-z0-9._-]+", "_", r.subject or r.kind)[:100]
            db.add(Ev(event_id="ov_" + secrets.token_hex(8), ts=now().isoformat(), device_id=r.device_id,
                      child_id=c.id, type="override_granted", subject=subj, duration_sec=0, policy_id=pol_ver))
        audit(db, ip(request), f"parent:{p.id}", f"request_{r.status}", f"child:{c.id}",
              before, ("đã duyệt" if r.status == "approved" else "đã từ chối") + extra_note); db.commit()
        if new_cmd:
            await push_device_ws(r.device_id, {"cmd_id": new_cmd.id, "type": new_cmd.type, "minutes": new_cmd.minutes})
        if policy_changed:
            await notify_policy_ws(db, c.id)
    return RedirectResponse(f"/children/{c.id}?tab=requests", 303)

# ---------- API cho agent ----------
def dev_auth(authorization: str = Header(""), db=Depends(get_db)):
    tok = authorization.removeprefix("Bearer ").strip()
    d = db.scalar(select(Device).where(Device.token_hash == sha(tok))) if tok else None
    if not d or d.revoked: raise HTTPException(401, "Thiết bị chưa được xác thực")
    if not d.token_expires or d.token_expires < now(): raise HTTPException(401, "Access token đã hết hạn")
    return d

class EnrollIn(BaseModel):
    code: str = Field(max_length=16); fingerprint: str = Field(max_length=200); name: str = Field("Máy của bé", max_length=40)
class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=16, max_length=200)
class HeartbeatIn(BaseModel):
    policy_version: int = 0; used_today_sec: int = 0; state: str = Field("ALLOWED", max_length=12); acks: list[int] = []
class EventIn(BaseModel):
    event_id: str = Field(min_length=8, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    ts: str = Field(max_length=40)
    type: Literal["app_start", "app_stop", "domain_query", "blocked_app", "blocked_domain", "quota_warning",
                  "locked", "unlock_request", "override_granted", "clock_anomaly", "agent_stopped"]
    subject: str = Field("", max_length=100, pattern=r"^[A-Za-z0-9._-]*$")   # chỉ tên file hoặc tên miền, không URL (NT2)
    duration_sec: int = Field(0, ge=0, le=86400); policy_id: int | None = None
class EventsIn(BaseModel):
    events: list[EventIn] = Field(max_length=200)
class ReqIn(BaseModel):
    kind: ReqKind
    subject: str = Field("", max_length=100, pattern=r"^[A-Za-z0-9._-]*$")
    reason: str = Field("", max_length=200); minutes: int = Field(0, ge=0, le=120)

@app.post("/api/device/enroll")
def enroll(request: Request, b: EnrollIn, db=Depends(get_db)):
    rate("enroll:" + ip(request), 10, 600)
    d, tok, rtok = make_device(db, request, b.code, b.name, b.fingerprint)
    return {"device_id": d.id, "token": tok, "refresh_token": rtok, "expires_in": 900,
            "pubkey": PUB, "child_name": db.get(Child, d.child_id).name}

_refresh_grace: dict[str, tuple[int, dt.datetime]] = {}   # hash refresh token vừa xoay -> (thiết bị, hạn dùng lại 1 lần)

@app.post("/api/device/refresh")
def refresh_token(b: RefreshIn, db=Depends(get_db)):
    h = sha(b.refresh_token)
    d = db.scalar(select(Device).where(Device.refresh_hash == h, Device.revoked == False))  # noqa: E712
    if not d and (g := _refresh_grace.pop(h, None)) and g[1] > now():
        # Rớt mạng đúng lúc server đã xoay token mà máy bé chưa nhận được: cho thử lại thay vì mất ghép đôi
        d = db.scalar(select(Device).where(Device.id == g[0], Device.revoked == False))  # noqa: E712
    if not d: raise HTTPException(401, "Refresh token không hợp lệ")
    for k in [k for k, g in _refresh_grace.items() if g[1] <= now()]: _refresh_grace.pop(k, None)
    if d.refresh_hash == h: _refresh_grace[h] = (d.id, now() + dt.timedelta(minutes=2))   # token dùng lại thì không gia hạn nữa
    tok, rtok = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    d.token_hash, d.refresh_hash, d.token_expires = sha(tok), sha(rtok), now() + ACCESS_TTL
    db.commit()
    return {"token": tok, "refresh_token": rtok, "expires_in": 900}

@app.post("/api/device/heartbeat")
def heartbeat(b: HeartbeatIn, d=Depends(dev_auth), db=Depends(get_db)):
    d.last_seen = now()
    if b.used_today_sec > 0:
        today_iso = (now() + TZ).date().isoformat()
        eid = f"scr_{d.id}_{today_iso}"
        dur = min(max(int(b.used_today_sec), 0), 86400)
        ts_now = now().isoformat()
        stmt = sqlite_insert(Ev).values(
            event_id=eid, ts=ts_now, device_id=d.id, child_id=d.child_id,
            type="screen_time", subject=d.name[:100], duration_sec=dur, policy_id=b.policy_version or None,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["event_id"],
            set_={"ts": ts_now, "duration_sec": dur, "policy_id": b.policy_version or None},
        )
        db.execute(stmt)
    for cid in b.acks:
        c = db.get(Command, cid)
        if c and c.device_id == d.id: c.status = "done"
    cmds = db.scalars(select(Command).where(Command.device_id == d.id, Command.status == "pending")).all()
    out = []
    for c in cmds:
        minutes = c.minutes
        if c.type == "pause":   # máy vừa có mạng lại: chỉ còn nghỉ phần chưa hết của 2 giờ, tính từ lúc phụ huynh bấm
            minutes = _pause_remaining(c)
            if minutes <= 0: c.status = "done"; continue
        out.append({"cmd_id": c.id, "type": c.type, "minutes": minutes})
    v = latest(db, d.child_id).version; db.commit()
    return {"latest_policy_version": v, "server_time": now().isoformat() + "Z", "tz_hours": TZ.total_seconds() / 3600,
            "commands": out}

class UninstallIn(BaseModel):
    email: str = Field(max_length=120); password: str = Field(max_length=200)
class UninstallDoneIn(BaseModel):
    ticket: str = Field(min_length=16, max_length=100)

@app.post("/api/device/uninstall")
def uninstall_authorize(request: Request, b: UninstallIn, d=Depends(dev_auth), db=Depends(get_db)):
    """Gỡ cài đặt hợp pháp (F4): chỉ mật khẩu của đúng phụ huynh sở hữu hồ sơ mới được chấp nhận."""
    rate("uninstall:" + ip(request), 10)
    owner = db.scalar(select(Parent).join(Child, Child.parent_id == Parent.id).where(
        Child.id == d.child_id, Parent.email == b.email.lower().strip()))
    status = verify_parent_password(db, owner, b.password)
    if status != 200:
        audit(db, ip(request), f"device:{d.id}", "uninstall_denied", f"child:{d.child_id}"); db.commit()
        raise HTTPException(403 if status == 401 else 429,
                            "Sai email hoặc mật khẩu phụ huynh" if status == 401 else "Tài khoản tạm khóa 15 phút do nhập sai nhiều lần")
    for k in [k for k, t in _uninstall_tickets.items() if t[1] <= now()]: _uninstall_tickets.pop(k, None)
    ticket = secrets.token_urlsafe(32)
    _uninstall_tickets[sha(ticket)] = (d.id, now() + dt.timedelta(minutes=10))
    audit(db, ip(request), f"parent:{owner.id}", "uninstall_authorized", f"child:{d.child_id}"); db.commit()
    return {"ticket": ticket}

@app.post("/api/device/uninstall/done")
def uninstall_done(request: Request, b: UninstallDoneIn, db=Depends(get_db)):
    """Máy đã gỡ xong: ghi sự kiện và thu hồi token. Phiếu dùng một lần, hết hạn sau 10 phút."""
    rate("uninstall:" + ip(request), 10)
    t = _uninstall_tickets.pop(sha(b.ticket), None)
    d = db.get(Device, t[0]) if t and t[1] > now() else None
    if not d or d.revoked: raise HTTPException(403, "Phiếu gỡ cài đặt không hợp lệ hoặc đã hết hạn")
    d.revoked = True
    db.add(Ev(event_id="un_" + secrets.token_hex(8), ts=now().isoformat(), device_id=d.id, child_id=d.child_id,
              type="agent_stopped", subject="uninstalled", duration_sec=0, policy_id=latest(db, d.child_id).version))
    audit(db, ip(request), f"device:{d.id}", "agent_uninstalled", f"child:{d.child_id}", d.name, "uninstalled"); db.commit()
    return {"ok": True}

@app.get("/api/device/policy")
def get_policy(d=Depends(dev_auth), db=Depends(get_db)):
    p = latest(db, d.child_id)
    return {"policy": json.loads(p.body), "sig": p.sig, "kid": "key-1", "pubkey": PUB}

@app.post("/api/device/events")
def ingest(b: EventsIn, d=Depends(dev_auth), db=Depends(get_db)):
    rows = []
    for e in b.events:
        try: t = dt.datetime.fromisoformat(e.ts.replace("Z", "+00:00"))
        except ValueError: raise HTTPException(422, f"ts không hợp lệ: {e.event_id}")
        if t.tzinfo: t = t.astimezone(dt.timezone.utc).replace(tzinfo=None)
        rows.append(dict(event_id=e.event_id, ts=t.isoformat(), device_id=d.id, child_id=d.child_id,   # id lấy từ token, không tin client
                         type=e.type, subject=e.subject, duration_sec=e.duration_sec, policy_id=e.policy_id))
    if rows: db.execute(sqlite_insert(Ev).on_conflict_do_nothing(), rows); db.commit()   # gửi lại không bị đếm đôi
    return {"acked": [r["event_id"] for r in rows]}

@app.post("/api/device/requests")
def new_request(b: ReqIn, d=Depends(dev_auth), db=Depends(get_db)):
    rate(f"req:{d.id}", 10, 3600)
    if b.kind == "unblock_domain" and b.subject: clean_domain(b.subject)   # chỉ kiểm tra, chuẩn hóa khi duyệt
    r = Req(child_id=d.child_id, device_id=d.id, kind=b.kind, subject=b.subject, reason=b.reason, minutes=b.minutes, created_at=now())
    db.add(r)
    pol_ver = latest(db, d.child_id).version
    ev_subj = re.sub(r"[^A-Za-z0-9._-]+", "_", b.subject or b.kind)[:100]
    db.add(Ev(event_id="req_" + secrets.token_hex(8), ts=now().isoformat(), device_id=d.id,
              child_id=d.child_id, type="unlock_request", subject=ev_subj, duration_sec=0, policy_id=pol_ver))
    db.commit(); return {"request_id": r.id}

@app.get("/api/device/me/requests")
def me_requests(d=Depends(dev_auth), db=Depends(get_db)):
    rows = db.scalars(select(Req).where(Req.device_id == d.id).order_by(Req.id.desc()).limit(15))
    return [{"id": r.id, "kind": r.kind, "subject": r.subject, "minutes": r.minutes,
             "reason": r.reason, "status": r.status, "created_at": r.created_at.isoformat() + "Z"} for r in rows]

@app.get("/api/device/me/report")   # bé xem được đúng báo cáo của mình (NT5)
def me_report(d=Depends(dev_auth), db=Depends(get_db)):
    pol = json.loads(latest(db, d.child_id).body); st = stats(db, d.child_id, pol)
    base_lim = policy_daily_limit_min(pol)
    extra = extra_today(db, d.id)
    eff_lim = max(0, base_lim + extra) if base_lim > 0 else 0
    return {"daily_limit_min": eff_lim, "base_daily_limit_min": base_lim,
            "weekday_limit_min": int(pol.get("weekday_limit_min", pol["daily_limit_min"])),
            "weekend_limit_min": int(pol.get("weekend_limit_min", pol["daily_limit_min"])),
            "extra_today_min": extra, **st}

@app.get("/api/device/me/audit")
def me_audit(d=Depends(dev_auth), db=Depends(get_db)):
    rows = db.scalars(select(Audit).where(Audit.target == f"child:{d.child_id}").order_by(Audit.id.desc()).limit(50))
    return [{"ts": a.ts.isoformat() + "Z", "actor": a.actor, "action": a.action, "label": ACTION_VI.get(a.action, a.action), "changed": changes(a.old, a.new) if a.new else []} for a in rows]

@app.websocket("/ws/device")
async def ws_device(ws: WebSocket):
    with SessionLocal() as db:
        tok = ws.headers.get("authorization", "").removeprefix("Bearer ").strip()
        d = db.scalar(select(Device).where(Device.token_hash == sha(tok))) if tok else None
        if not d or d.revoked or not d.token_expires or d.token_expires < now():
            await ws.close(code=4401); return
        did = d.id
    await ws.accept(); live[did] = ws
    try:
        while True:
            m = await ws.receive_json()
            if "ack" in m:
                with SessionLocal() as db:
                    c = db.get(Command, int(m["ack"]))
                    if c and c.device_id == did: c.status = "done"; db.commit()
    except WebSocketDisconnect: pass
    finally:   # máy bé có thể đã nối lại bằng socket mới trước khi socket cũ báo đứt
        if live.get(did) is ws: live.pop(did, None)


# ---------- web cho bé («Máy của em») ----------
def set_kid_cookies(response, tok, rtok):
    opts = dict(httponly=True, samesite="lax", secure=os.getenv("OGK_SECURE") == "1")
    response.set_cookie("ogk_kid", tok, max_age=int(ACCESS_TTL.total_seconds()), **opts)
    response.set_cookie("ogk_kid_refresh", rtok, max_age=2592000, path="/kid", **opts)

@app.middleware("http")
async def kid_token_cookies(request: Request, call_next):
    request.state.kid_tokens = None
    response = await call_next(request)
    if request.state.kid_tokens: set_kid_cookies(response, *request.state.kid_tokens)
    return response

def kid_device(request: Request, db):
    """Thiết bị của trang /kid. Access token hết hạn sau 15 phút thì cấp token mới bằng refresh token."""
    tok, rtok = request.cookies.get("ogk_kid"), request.cookies.get("ogk_kid_refresh")
    d = db.scalar(select(Device).where(Device.token_hash == sha(tok), Device.revoked == False)) if tok else None  # noqa: E712
    if d and d.token_expires and d.token_expires >= now(): return d
    d = db.scalar(select(Device).where(Device.refresh_hash == sha(rtok), Device.revoked == False)) if rtok else None  # noqa: E712
    if not d: return None
    # Refresh token của web không xoay vòng: hai yêu cầu gửi cùng lúc không làm bé mất ghép đôi
    tok = secrets.token_urlsafe(32)
    d.token_hash, d.token_expires = sha(tok), now() + ACCESS_TTL; db.commit()
    request.state.kid_tokens = (tok, rtok)
    return d

def kid_of(request: Request, db=Depends(get_db)):
    d = kid_device(request, db)
    if not d: raise HTTPException(303, headers={"Location": "/kid"})
    # Gắn với thiết bị, không gắn với access token, để biểu mẫu đang mở vẫn gửi được sau khi token đổi
    request.state.csrf = sha(KEY.sign(f"kid-csrf:{d.id}:{d.fp_hash}".encode()).hex())[:32]
    return d

async def kid_csrf(request: Request, d=Depends(kid_of)):
    form = await request.form()
    if not secrets.compare_digest(str(form.get("csrf", "")), request.state.csrf): raise HTTPException(403, "CSRF token không hợp lệ")

def process_commands(db, d):   # web của bé đóng vai agent: nhận lệnh đang chờ
    for c in db.scalars(select(Command).where(Command.device_id == d.id, Command.status == "pending")): c.status = "done"
    d.last_seen = now(); db.commit()

def _pause_remaining(c) -> int:
    left = (c.created_at + dt.timedelta(minutes=c.minutes) - now()).total_seconds()
    return max(0, -int(-left // 60))

def pause_left_min(db, did) -> int:
    """Số phút tạm nghỉ còn lại; bấm «Khóa máy» hoặc «Kết thúc tạm nghỉ» thì hết ngay."""
    c = db.scalar(select(Command).where(Command.device_id == did, Command.type.in_(["pause", "resume", "lock"])).order_by(Command.id.desc()).limit(1))
    return _pause_remaining(c) if c and c.type == "pause" else 0

def lock_state(db, did):
    c = db.scalar(select(Command).where(Command.device_id == did, Command.type.in_(["lock", "unlock", "pause"])).order_by(Command.id.desc()).limit(1))
    return bool(c and c.type == "lock")

def extra_today(db, did):
    start = dt.datetime.combine((now() + TZ).date(), dt.time()) - TZ
    cmds = db.scalars(select(Command).where(Command.device_id == did, Command.type.in_(["add_time", "sub_time"]), Command.created_at >= start))
    return sum(c.minutes if c.type == "add_time" else -c.minutes for c in cmds)

def child_extra_today(db, cid) -> int:
    devs = db.scalars(select(Device).where(Device.child_id == cid, Device.revoked == False)).all()  # noqa: E712
    return extra_today(db, devs[-1].id) if devs else 0

def kid_rev(db, d):
    reqs = db.scalars(select(Req).where(Req.device_id == d.id)).all()
    key = f"{latest(db, d.child_id).version}|{lock_state(db, d.id)}|{extra_today(db, d.id)}|{pause_left_min(db, d.id) > 0}|" + ",".join(f"{r.id}{r.status}" for r in reqs)
    return sha(key)[:12]

@app.get("/kid")
def kid_entry(request: Request, db=Depends(get_db)):
    if kid_device(request, db):
        return RedirectResponse("/kid/home", 303)
    return page(request, "kid.html", mode="pair")

@app.post("/kid/pair")
def kid_pair(request: Request, code: str = Form(...), name: str = Form("Máy của em"), agree: str = Form(""), db=Depends(get_db)):
    rate("kidpair:" + ip(request), 10, 600)
    if not agree: return page(request, "kid.html", 400, mode="pair", error="Em cần đọc và đồng ý trước khi ghép đôi.")
    try: d, tok, rtok = make_device(db, request, code, name.strip()[:40] or "Máy của em", request.headers.get("user-agent", "web"))
    except HTTPException as e: return page(request, "kid.html", 400, mode="pair", error=e.detail)
    r = RedirectResponse("/kid/home", 303)
    set_kid_cookies(r, tok, rtok)
    return r

@app.get("/kid/home")
def kid_home(request: Request, m: str = "", d=Depends(kid_of), db=Depends(get_db)):
    process_commands(db, d)
    pol = json.loads(latest(db, d.child_id).body); st = stats(db, d.child_id, pol); gs, nowpct = groups_view(pol, st)
    extra = extra_today(db, d.id)
    base_lim = policy_daily_limit_min(pol)
    eff_limit = max(0, base_lim + extra) if base_lim > 0 else 0
    reqs = db.scalars(select(Req).where(Req.device_id == d.id).order_by(Req.id.desc()).limit(10)).all()
    notes = db.scalars(select(Command).where(Command.device_id == d.id, Command.type != "wipe_local").order_by(Command.id.desc()).limit(5)).all()
    log = [dict(ts=a.ts + TZ, what=changes(a.old, a.new) if a.new else [], action=a.action)
           for a in db.scalars(select(Audit).where(Audit.target == f"child:{d.child_id}").order_by(Audit.id.desc()).limit(8))]
    return page(request, "kid.html", mode="home", child=db.get(Child, d.child_id), pol=pol, st=st, gs=gs, nowpct=nowpct,
                limit=eff_limit, extra=extra, locked=lock_state(db, d.id), pause_left=pause_left_min(db, d.id), reqs=reqs, notes=notes,
                log=log, rev=kid_rev(db, d), m=m, tz=TZ)

@app.post("/kid/request")
def kid_request(kind: ReqKind = Form(...), subject: str = Form(""), minutes: int = Form(0),
                reason: str = Form(""), d=Depends(kid_of), ok=Depends(kid_csrf), db=Depends(get_db)):
    rate(f"req:{d.id}", 10, 3600)
    if subject and not EXE.match(subject): raise HTTPException(422)
    db.add(Req(child_id=d.child_id, device_id=d.id, kind=kind, subject=subject, reason=reason.strip()[:200],
               minutes=min(max(minutes, 0), 120), created_at=now()))
    pol_ver = latest(db, d.child_id).version
    ev_subj = re.sub(r"[^A-Za-z0-9._-]+", "_", subject or kind)[:100]
    db.add(Ev(event_id="req_" + secrets.token_hex(8), ts=now().isoformat(), device_id=d.id,
              child_id=d.child_id, type="unlock_request", subject=ev_subj, duration_sec=0, policy_id=pol_ver))
    db.commit()
    return RedirectResponse("/kid/home?m=sent", 303)

@app.post("/kid/simulate")   # chỉ để demo: giả lập em vừa dùng một app, agent thật sẽ tự gửi sự kiện này
def kid_simulate(exe: str = Form(...), minutes: int = Form(...), d=Depends(kid_of), ok=Depends(kid_csrf), db=Depends(get_db)):
    pol = json.loads(latest(db, d.child_id).body)
    a = next((x for x in pol["apps"] if x["exe"] == exe), None)
    if not a: raise HTTPException(404)
    minutes = min(max(minutes, 1), 120); st = stats(db, d.child_id, pol)
    g = next(x for x in groups_view(pol, st)[0] if x["id"] == a["group"])
    base_lim = policy_daily_limit_min(pol)
    limit = max(0, base_lim + extra_today(db, d.id)) if base_lim > 0 else 0
    reason = ("locked" if lock_state(db, d.id) else "disabled" if not a["enabled"] else "closed" if g["cls"] == "off"
              else "limit" if base_lim > 0 and st["used_today"] + minutes > limit else "")
    db.add(Ev(event_id=secrets.token_hex(8), ts=now().isoformat(), device_id=d.id, child_id=d.child_id,
              type="blocked_app" if reason else "app_stop", subject=exe, duration_sec=0 if reason else minutes * 60, policy_id=pol["version"]))
    db.commit()
    return RedirectResponse("/kid/home?m=" + (reason or "used"), 303)

@app.post("/kid/state")
def kid_state(request: Request, d=Depends(kid_of), db=Depends(get_db)):
    if not secrets.compare_digest(request.headers.get("x-csrf", ""), request.state.csrf): raise HTTPException(403)
    process_commands(db, d); return {"rev": kid_rev(db, d)}
