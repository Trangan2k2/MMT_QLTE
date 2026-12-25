"""Tạo tài khoản quản trị: python scripts/create_admin.py admin@example.com   (mật khẩu được hỏi, không hiện ra màn hình)"""
import getpass, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sqlalchemy import select
from app.main import SessionLocal, Parent, hash_pw

if len(sys.argv) != 2: sys.exit(__doc__)
email = sys.argv[1].lower().strip()
pw = getpass.getpass("Mật khẩu (ít nhất 10 ký tự): ")
if len(pw) < 10: sys.exit("Mật khẩu ngắn hơn 10 ký tự.")
with SessionLocal() as db:
    if db.scalar(select(Parent).where(Parent.email == email)): sys.exit("Email này đã có tài khoản.")
    db.add(Parent(email=email, pw_hash=hash_pw(pw), role="admin")); db.commit()
print("Đã tạo tài khoản quản trị", email)
