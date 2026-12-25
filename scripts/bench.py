"""Đo số liệu cho phụ lục kỹ thuật (F2, M4). Chạy trên máy của trẻ khi agent đang bật.

    python scripts/bench.py domains                     # chặn/không chặn bộ tên miền kiểm thử
    python scripts/bench.py dns --direct 1.1.1.1        # độ trễ DNS p50/p95: có và không có agent
    python scripts/bench.py resource --seconds 60       # CPU, RAM của agent (mỗi giây một mẫu)
    python scripts/bench.py policy --server http://IP:8000 --email phuhuynh@demo.vn --child 1
                                                        # độ trễ áp chính sách từ dashboard tới agent

Mỗi lệnh lưu số liệu thô vào results/<tên>.csv và in tóm tắt.
"""
import argparse, csv, getpass, os, re, socket, statistics, struct, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")


def query(name, server, port, timeout=3.0):
    """Gửi truy vấn A. Trả về (rcode, số bản ghi, mili giây); rcode = None nếu quá thời gian."""
    txid = os.urandom(2)
    pkt = txid + struct.pack("!HHHHH", 0x0100, 1, 0, 0, 0)
    pkt += b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack("!HH", 1, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout); t = time.perf_counter()
        try:
            s.sendto(pkt, (server, port)); data = s.recv(4096)
        except (socket.timeout, ConnectionError):
            return None, 0, (time.perf_counter() - t) * 1000
    return data[3] & 15, struct.unpack("!H", data[6:8])[0], (time.perf_counter() - t) * 1000


def save(name, header, rows):
    out = Path("results"); out.mkdir(exist_ok=True)
    with open(out / f"{name}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)
    print(f"Số liệu thô: {out / (name + '.csv')}")


def summary(label, v):
    q = statistics.quantiles(v, n=100, method="inclusive")
    print(f"{label}: n={len(v)}  p50={q[49]:.1f}  p95={q[94]:.1f}  min={min(v):.1f}  max={max(v):.1f}")


def cmd_domains(a):
    col = "het_han_muc" if a.over_quota else "trong_gio"
    rows, hit, need, fp, edu, lost = [], 0, 0, 0, 0, 0
    for r in csv.DictReader(open(ROOT / "tests" / "data_domains.csv", encoding="utf-8")):
        rc, _n, ms = query(r["ten_mien"], a.dns, a.port)
        got = "khong_tra_loi" if rc is None else "chan" if rc == 3 else "cho_phep"
        lost += rc is None
        if r[col] == "chan": need += 1; hit += got == "chan"
        if r["nhom"] == "giao_duc": edu += 1; fp += got == "chan"
        rows.append([r["ten_mien"], r["nhom"], r[col], got, f"{ms:.1f}"])
        if got != r[col]: print(f"  khác mong đợi: {r['ten_mien']} mong đợi {r[col]}, thực tế {got}")
    save("domains_het_han_muc" if a.over_quota else "domains", ["ten_mien", "nhom", "mong_doi", "thuc_te", "ms"], rows)
    print(f"Chặn đúng {hit}/{need} ({hit * 100 / need:.1f}%), giáo dục bị chặn nhầm {fp}/{edu}, không trả lời {lost}")


def cmd_dns(a):
    names = ["wikipedia.org", "khanacademy.org", "python.org", "nasa.gov", "duolingo.com", "geogebra.org"]
    rows = []
    for label, srv, port in (("co_agent", a.dns, a.port), ("khong_agent", a.direct, 53)):
        query(names[0], srv, port); v = []
        for i in range(a.n):
            rc, _n, ms = query(names[i % len(names)], srv, port)
            rows.append([label, names[i % len(names)], rc, f"{ms:.2f}"])
            if rc is not None: v.append(ms)
            time.sleep(0.05)
        if len(v) > 1: summary(f"{label} (ms)", v)
        if len(v) < a.n: print(f"  {label}: {a.n - len(v)} truy vấn không có trả lời")
    save("dns", ["che_do", "ten_mien", "rcode", "ms"], rows)


def cmd_resource(a):
    import psutil
    ps = [p for p in psutil.process_iter(["cmdline"]) if p.pid != os.getpid()
          and re.search(r"agent[./\\](start|service|win_service)", " ".join(p.info["cmdline"] or []))]
    if not ps: sys.exit("Không thấy tiến trình agent nào đang chạy.")
    print("Tiến trình:", [p.pid for p in ps]); rows = []
    for p in ps: p.cpu_percent()
    for i in range(a.seconds):
        time.sleep(1)
        rows.append([i + 1, sum(p.cpu_percent() for p in ps), sum(p.memory_info().rss for p in ps) / 2**20])
    summary("CPU (% của một nhân)", [r[1] for r in rows]); summary("RAM (MB)", [r[2] for r in rows])
    save(f"resource_{a.label}", ["giay", "cpu_phan_tram", "ram_mb"], rows)


def cmd_policy(a):
    import httpx
    from agent.start import resolve_data_dir
    from agent.tray_ui import resolve_ipc_token
    pw = os.getenv("OGK_BENCH_PASSWORD") or getpass.getpass("Mật khẩu phụ huynh: ")
    web = httpx.Client(base_url=a.server, follow_redirects=True, trust_env=False, timeout=10, verify=a.ca_file or True)
    if "/login" in str(web.post("/login", data={"email": a.email, "password": pw}).url): sys.exit("Đăng nhập không thành công.")
    html = web.get(f"/children/{a.child}?tab=apps").text
    csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)
    old = {k: re.search(rf'name="{k}"[^>]*value="(\d+)"', html).group(1) for k in ("weekday", "weekend")}
    ipc = httpx.Client(base_url=f"http://127.0.0.1:{a.ipc_port}", trust_env=False, timeout=3,
                       headers={"X-IPC-Token": resolve_ipc_token(data_dir=resolve_data_dir(a.data_dir))})
    ver = lambda: ipc.get("/status").raise_for_status().json()["policy_version"]
    rows, v = [], []
    try:
        for i in range(a.n):
            before = ver(); t = time.perf_counter()
            web.post(f"/children/{a.child}/limit", data={"csrf": csrf, "weekday": 200 + i % 2, "weekend": 200 + i % 2}).raise_for_status()
            while ver() == before and time.perf_counter() - t < 90: time.sleep(0.02)
            ms = (time.perf_counter() - t) * 1000; v.append(ms); rows.append([i + 1, f"{ms:.0f}"]); time.sleep(0.2)
    finally:
        web.post(f"/children/{a.child}/limit", data={"csrf": csrf, **old})   # trả lại hạn mức cũ
    summary("Dashboard tới agent (ms)", v); save("policy", ["lan", "ms"], rows)


p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sp = p.add_subparsers(dest="cmd", required=True)
for name in ("domains", "dns"):
    s = sp.add_parser(name); s.add_argument("--dns", default="127.0.0.1"); s.add_argument("--port", type=int, default=53)
    if name == "domains": s.add_argument("--over-quota", action="store_true", help="agent đang hết hạn mức ngày")
    else: s.add_argument("--direct", default="1.1.1.1"); s.add_argument("--n", type=int, default=60)
s = sp.add_parser("resource"); s.add_argument("--seconds", type=int, default=60); s.add_argument("--label", default="ranh")
s = sp.add_parser("policy"); s.add_argument("--server", default="http://127.0.0.1:8000"); s.add_argument("--email", required=True)
s.add_argument("--child", type=int, required=True); s.add_argument("--n", type=int, default=30); s.add_argument("--ca-file", default="")
s.add_argument("--ipc-port", type=int, default=47831); s.add_argument("--data-dir", default="")
if __name__ == "__main__":
    a = p.parse_args(); globals()["cmd_" + a.cmd](a)
