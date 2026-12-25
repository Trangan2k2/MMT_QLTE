"""Tạo tài khoản phụ huynh ngay trên máy chủ (dùng khi đã khóa đăng ký công khai bằng OGK_REGISTER=closed).

  python scripts/create_parent.py             # thêm một tài khoản
  python scripts/create_parent.py --if-none   # chỉ hỏi khi CSDL chưa có tài khoản nào
"""
import getpass, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sqlalchemy import select
from app.main import audit, hash_pw
from app.models import Parent, SessionLocal

with SessionLocal() as db:
    if "--if-none" in sys.argv and db.scalar(select(Parent).limit(1)):
        sys.exit(0)
    print("=== Tạo tài khoản phụ huynh ===")
    email = input("Email: ").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        sys.exit("Email chưa đúng.")
    if db.scalar(select(Parent).where(Parent.email == email)):
        sys.exit("Email này đã có tài khoản.")
    pw = getpass.getpass("Mật khẩu (ít nhất 10 ký tự): ")
    if len(pw) < 10:
        sys.exit("Mật khẩu ngắn hơn 10 ký tự.")
    if getpass.getpass("Nhập lại mật khẩu: ") != pw:
        sys.exit("Hai lần nhập không khớp.")
    p = Parent(email=email, pw_hash=hash_pw(pw)); db.add(p); db.flush()
    audit(db, "local", f"parent:{p.id}", "register", f"parent:{p.id}"); db.commit()
    print("Đã tạo tài khoản", email)
