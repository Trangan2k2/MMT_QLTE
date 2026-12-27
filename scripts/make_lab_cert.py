"""Tạo CA phòng lab và chứng chỉ máy chủ cho HTTPS trong mạng LAN.

    python scripts/make_lab_cert.py 192.168.1.10 localhost

Kết quả trong thư mục certs/: ca.pem (chép sang máy của trẻ để ghim), server.pem và server_key.pem (giữ trên máy chủ).
Khóa riêng của CA không được ghi ra đĩa, nên không ai ký thêm được chứng chỉ bằng CA này.
"""
import datetime as dt, ipaddress, os, sys
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def san(host):
    try: return x509.IPAddress(ipaddress.ip_address(host))
    except ValueError: return x509.DNSName(host)


def make(hosts, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    name = lambda cn: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    usage = lambda ca: x509.KeyUsage(not ca, False, False, False, False, ca, ca, False, False)
    ski = x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())
    build = lambda subj, pub: (x509.CertificateBuilder().subject_name(name(subj)).issuer_name(name("OGK Lab CA"))
        .public_key(pub).serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=180)))
    ca = (build("OGK Lab CA", ca_key.public_key()).add_extension(x509.BasicConstraints(True, 0), True)
        .add_extension(usage(True), True).add_extension(ski, False).sign(ca_key, hashes.SHA256()))
    crt = (build(hosts[0], key.public_key()).add_extension(x509.BasicConstraints(False, None), True)
        .add_extension(usage(False), True).add_extension(x509.SubjectAlternativeName([san(h) for h in hosts]), False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ski), False)
        .sign(ca_key, hashes.SHA256()))
    (out / "ca.pem").write_bytes(ca.public_bytes(ser.Encoding.PEM))
    (out / "server.pem").write_bytes(crt.public_bytes(ser.Encoding.PEM))
    fd = os.open(out / "server_key.pem", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")   # Windows mặc định cp1252, in tiếng Việt sẽ lỗi khi bị chuyển hướng
    if len(sys.argv) < 2: sys.exit(__doc__)
    make(sys.argv[1:], Path("certs"))
    print("Đã tạo certs/ca.pem, certs/server.pem, certs/server_key.pem")
