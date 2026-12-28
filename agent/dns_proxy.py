"""DNS Proxy cục bộ (127.0.0.1:53 UDP+TCP) lọc tên miền theo danh mục, hạn mức limit, SafeSearch, DoH và NT6."""
import ipaddress
import json
import re
import secrets
import socket
import struct
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable

from .config import (
    COMPANION_DOMAINS,
    DEFAULT_UPSTREAM_DNS,
    DOH_ENDPOINTS,
    PERMANENT_EXEMPT_DOMAINS,
    SAFESEARCH_CNAME_MAP,
    SAFESEARCH_FALLBACK_IPS,
    second_level_domain,
)

MAX_RESOLVED_IPS = 4096   # số IP nhớ trong RAM để biết kết nối đang mở thuộc trang nào
_REPORTABLE_DOMAIN_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def load_catalog(path: str | Path | None = None) -> dict[str, str]:
    p = Path(path) if path else Path(__file__).with_name("domains_catalog.json")
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {k.lower().strip("."): v for k, v in data.items()}


def match_domain_suffix(domain: str, domain_set_or_map) -> str | None:
    d = domain.lower().strip(".")
    parts = d.split(".")
    for i in range(len(parts)):
        cand = ".".join(parts[i:])
        if cand in domain_set_or_map:
            return cand
    return None


def classify_domain(domain: str, catalog: dict[str, str]) -> str:
    hit = match_domain_suffix(domain, catalog)
    return catalog[hit] if hit else "unclassified"


def _norm_domain(raw) -> str:
    return str(raw or "").strip().lower().strip(".")


def _expand_companions(domains) -> set[str]:
    out: set[str] = set()
    for d in domains:
        out.add(d)
        out.update(COMPANION_DOMAINS.get(d, ()))
    return out


def policy_domain_sets(policy: dict) -> tuple[set[str], set[str], set[str]]:
    """Trả về (exempt, exempt kèm CDN đi theo, custom_block kèm CDN đi theo) đã chuẩn hóa."""
    exempt = {d for d in map(_norm_domain, policy.get("exempt", [])) if d}
    # "www.tiktok.com" phải chặn cả tiktok.com, m.tiktok.com và CDN chứ không chỉ riêng host www
    custom = {d.removeprefix("www.") for d in map(_norm_domain, policy.get("custom_block", [])) if d}
    return exempt, _expand_companions(d.removeprefix("www.") for d in exempt) | exempt, _expand_companions(custom)


def decide_domain(
    domain: str,
    policy: dict,
    catalog: dict[str, str],
    runtime_state: dict | None = None,
) -> tuple[str, str]:
    """Trả về (action, detail): action thuộc {'allow', 'block', 'safesearch'}."""
    d = domain.lower().strip(".")
    # 1. NT6: Miễn chặn vĩnh viễn + danh sách exempt của phụ huynh
    if match_domain_suffix(d, PERMANENT_EXEMPT_DOMAINS):
        return "allow", "nt6_exempt"
    exempt, exempt_all, custom_block = policy_domain_sets(policy)
    if match_domain_suffix(d, exempt):
        return "allow", "parent_exempt"

    # 2. F2: Chặn các điểm cuối DNS-over-HTTPS (DoH)
    if match_domain_suffix(d, DOH_ENDPOINTS):
        return "block", "doh_endpoint"

    # 2.5. Danh sách tên miền chặn thủ công của phụ huynh (kèm tên miền CDN/media đi kèm)
    if match_domain_suffix(d, custom_block):
        return "block", "parent_block"

    # 2.6. CDN/media đi kèm trang đã được miễn chặn (mở youtube.com thì googlevideo.com cũng phải mở)
    if match_domain_suffix(d, exempt_all):
        return "allow", "parent_exempt"

    # 3. Phân loại 6 nhóm & kiểm tra trạng thái khóa máy / hạn mức "limit"
    cat = classify_domain(d, catalog)
    rule = policy.get("web", {}).get(cat, "allow")
    if rule == "block":
        return "block", cat
    if runtime_state:
        if runtime_state.get("locked"):
            return "block", "device_locked"
        if rule == "limit" and (runtime_state.get("daily_exhausted") or runtime_state.get("fun_blocked")):
            return "block", f"{cat}_limit"

    # 4. F2: Cưỡng chế SafeSearch / YouTube Restricted Mode khi tên miền được phép truy cập
    if policy.get("safesearch", True) and d in SAFESEARCH_CNAME_MAP:
        return "safesearch", SAFESEARCH_CNAME_MAP[d]

    return "allow", cat


def collect_blocked_domains(policy: dict, catalog: dict[str, str], runtime_state: dict | None = None) -> set[str]:
    """Thu thập danh sách tên miền cần chặn (phục vụ đồng bộ tệp hosts dự phòng trên Windows)."""
    if runtime_state and runtime_state.get("paused"):
        return set()
    exempt, exempt_all, custom_block = policy_domain_sets(policy)

    def _is_exempt(dom: str, exempt_set: set[str]) -> bool:
        return bool(match_domain_suffix(dom, PERMANENT_EXEMPT_DOMAINS) or match_domain_suffix(dom, exempt_set))

    blocked: set[str] = {d for d in custom_block if not _is_exempt(d, exempt)}

    web_rules = policy.get("web", {})
    limit_active = bool(runtime_state and (runtime_state.get("daily_exhausted") or runtime_state.get("fun_blocked")))
    for dom, cat in catalog.items():
        d = dom.lower().strip(".")
        if not d or d.endswith(".example") or _is_exempt(d, exempt_all):
            continue
        rule = web_rules.get(cat, "allow")
        if rule == "block" or (rule == "limit" and limit_active):
            blocked.add(d)

    return blocked


def parse_dns_question(packet: bytes) -> tuple[str, int, int, int] | None:
    """Trả về (qname, qtype, qclass, question_end_offset) hoặc None nếu gói không hợp lệ."""
    if len(packet) < 12:
        return None
    qdcount = struct.unpack("!H", packet[4:6])[0]
    if qdcount < 1:
        return None
    idx = 12
    labels = []
    while idx < len(packet):
        length = packet[idx]
        idx += 1
        if length == 0:
            break
        if length > 63 or idx + length > len(packet):
            return None
        labels.append(packet[idx:idx + length].decode("ascii", errors="ignore"))
        idx += length
    if idx + 4 > len(packet):
        return None
    qtype, qclass = struct.unpack("!HH", packet[idx:idx + 4])
    return ".".join(labels).lower(), qtype, qclass, idx + 4


def build_nxdomain(query: bytes, q_end: int) -> bytes:
    txid = query[:2]
    req_flags = struct.unpack("!H", query[2:4])[0]
    rd = req_flags & 0x0100
    resp_flags = 0x8000 | rd | 0x0080 | 3   # QR=1, RA=1, RCODE=3 (NXDOMAIN)
    header = txid + struct.pack("!HHHHH", resp_flags, 1, 0, 0, 0)
    return header + query[12:q_end]


def build_servfail(query: bytes, q_end: int) -> bytes:
    """Máy chủ DNS phía trên không trả lời: báo SERVFAIL (lỗi mạng thật), không lẫn với NXDOMAIN của luật chặn (NT4)."""
    rd = struct.unpack("!H", query[2:4])[0] & 0x0100
    return query[:2] + struct.pack("!HHHHH", 0x8000 | rd | 0x0080 | 2, 1, 0, 0, 0) + query[12:q_end]


def build_empty_noerror(query: bytes, q_end: int) -> bytes:
    """Trả NOERROR với 0 bản ghi (dùng chặn AAAA/HTTPS của SafeSearch để ép trình duyệt dùng bản ghi A an toàn)."""
    txid = query[:2]
    req_flags = struct.unpack("!H", query[2:4])[0]
    rd = req_flags & 0x0100
    resp_flags = 0x8000 | rd | 0x0080       # QR=1, RA=1, RCODE=0 (NOERROR), ANCOUNT=0
    header = txid + struct.pack("!HHHHH", resp_flags, 1, 0, 0, 0)
    return header + query[12:q_end]


def build_a_response(query: bytes, q_end: int, ip_str: str, ttl: int = 60) -> bytes:
    txid = query[:2]
    req_flags = struct.unpack("!H", query[2:4])[0]
    rd = req_flags & 0x0100
    resp_flags = 0x8000 | rd | 0x0080       # QR=1, RA=1, NOERROR
    header = txid + struct.pack("!HHHHH", resp_flags, 1, 1, 0, 0)
    answer = struct.pack("!HHHIH", 0xC00C, 1, 1, ttl, 4) + socket.inet_aton(ip_str)
    return header + query[12:q_end] + answer


def _skip_dns_name(buf: bytes | bytearray, offset: int) -> int | None:
    n = len(buf)
    idx = offset
    while idx < n:
        length = buf[idx]
        if length == 0:
            return idx + 1
        if (length & 0xC0) == 0xC0:
            if idx + 2 > n:
                return None
            return idx + 2
        if length > 63:
            return None
        idx += 1 + length
        if idx > n:
            return None
    return None


def clamp_dns_ttl(packet: bytes, max_ttl: int = 30) -> bytes:
    """Giới hạn TTL bản ghi A/AAAA/CNAME xuống tối đa max_ttl giây để luật mới có hiệu lực nhanh."""
    if len(packet) < 12:
        return packet
    qdcount, ancount, nscount, arcount = struct.unpack("!HHHH", packet[4:12])
    if ancount == 0:
        return packet
    buf = bytearray(packet)
    idx = 12
    for _ in range(qdcount):
        nxt = _skip_dns_name(buf, idx)
        if nxt is None or nxt + 4 > len(buf):
            return packet
        idx = nxt + 4
    total_rr = ancount + nscount + arcount
    for _ in range(total_rr):
        nxt = _skip_dns_name(buf, idx)
        if nxt is None or nxt + 10 > len(buf):
            return packet
        rtype, _rclass, ttl, rdlength = struct.unpack("!HHIH", buf[nxt:nxt + 10])
        if rtype in (1, 28, 5) and ttl > max_ttl:
            struct.pack_into("!I", buf, nxt + 4, max_ttl)
        idx = nxt + 10 + rdlength
        if idx > len(buf):
            return packet
    return bytes(buf)


def answer_ips(packet: bytes) -> list[str]:
    """Các địa chỉ A/AAAA trong phần trả lời; gói hỏng thì trả danh sách rỗng."""
    if len(packet) < 12:
        return []
    qdcount, ancount = struct.unpack("!HH", packet[4:8])
    idx = 12
    for _ in range(qdcount):
        nxt = _skip_dns_name(packet, idx)
        if nxt is None:
            return []
        idx = nxt + 4
    ips = []
    for _ in range(ancount):
        nxt = _skip_dns_name(packet, idx)
        if nxt is None or nxt + 10 > len(packet):
            break
        rtype, _rclass, _ttl, rdlength = struct.unpack("!HHIH", packet[nxt:nxt + 10])
        rdata = packet[nxt + 10:nxt + 10 + rdlength]
        if (rtype, len(rdata)) in ((1, 4), (28, 16)):
            ips.append(str(ipaddress.ip_address(rdata)))
        idx = nxt + 10 + rdlength
    return ips


def _is_reportable_domain(sld: str) -> bool:
    if not sld or len(sld) > 100 or "." not in sld:
        return False
    low = sld.lower()
    if low.endswith(".arpa") or low.endswith(".local"):
        return False
    return bool(_REPORTABLE_DOMAIN_RE.match(sld))


def _recv_exact(sock: socket.socket, size: int) -> bytes | None:
    chunks = bytearray()
    while len(chunks) < size:
        part = sock.recv(size - len(chunks))
        if not part:
            return None
        chunks.extend(part)
    return bytes(chunks)


class DNSProxyServer:
    def __init__(
        self,
        get_policy: Callable[[], dict],
        catalog: dict[str, str] | None = None,
        on_event: Callable[[str, str, str], None] | None = None,
        get_runtime_state: Callable[[], dict] | None = None,
        listen_host: str = "127.0.0.1",
        listen_port: int = 53,
        upstream_host: str = DEFAULT_UPSTREAM_DNS,
        upstream_port: int = 53,
        upstream_servers: list[tuple[str, int]] | None = None,
        always_allow_hosts: set[str] | None = None,
    ):
        # Máy chủ OGK phải luôn phân giải được, nếu không máy đang khóa sẽ không nhận được lệnh mở khóa
        self.always_allow_hosts = {_norm_domain(h) for h in (always_allow_hosts or ()) if h}
        self.get_policy = get_policy
        self.catalog = catalog if catalog is not None else load_catalog()
        self.on_event = on_event
        self.get_runtime_state = get_runtime_state
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.upstream_host = upstream_host
        self.upstream_port = upstream_port
        self._upstream_lock = threading.Lock()
        self._upstream_servers: list[tuple[str, int]] = list(upstream_servers or [])
        self._upstream_down_until: dict[tuple[str, int], float] = {}
        # IP -> các tên miền đã phân giải ra nó. Chỉ nằm trong RAM, không ghi đĩa và không gửi lên máy chủ (NT2)
        self._resolved: OrderedDict[str, set[str]] = OrderedDict()
        self._resolved_lock = threading.Lock()
        self._sock: socket.socket | None = None
        self._sock6: socket.socket | None = None
        self._tcp_sock: socket.socket | None = None
        self._tcp_sock6: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread6: threading.Thread | None = None
        self._tcp_thread: threading.Thread | None = None
        self._tcp_thread6: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        return self._sock.getsockname()[1] if self._sock else self.listen_port

    @property
    def ipv6_active(self) -> bool:
        return self._sock6 is not None

    def set_upstream_servers(self, servers: list[tuple[str, int]]) -> None:
        cleaned = [(str(h).strip(), int(p)) for h, p in servers if h and int(p) > 0]
        with self._upstream_lock:
            self._upstream_servers = cleaned

    def _effective_upstreams(self) -> list[tuple[str, int]]:
        with self._upstream_lock:
            configured = list(self._upstream_servers)
        if configured:
            candidates = configured + [(self.upstream_host, self.upstream_port), ("8.8.8.8", 53)]
        elif (self.upstream_host, self.upstream_port) != (DEFAULT_UPSTREAM_DNS, 53):
            return [(self.upstream_host, self.upstream_port)]
        else:
            candidates = [(self.upstream_host, self.upstream_port), ("8.8.8.8", 53)]
        deduped: list[tuple[str, int]] = []
        for item in candidates:
            if item not in deduped:
                deduped.append(item)
        # Upstream vừa lỗi (ví dụ DNS của mạng Wi-Fi cũ) bị xếp cuối 30s để không làm chậm mọi truy vấn
        now_m = time.monotonic()
        return sorted(deduped, key=lambda it: self._upstream_down_until.get(it, 0.0) > now_m)

    def _remember(self, qname: str, resp: bytes | None) -> bytes | None:
        ips = answer_ips(resp) if resp else []
        with self._resolved_lock:
            for ip in ips:
                self._resolved.setdefault(ip, set()).add(qname)
                self._resolved.move_to_end(ip)
            while len(self._resolved) > MAX_RESOLVED_IPS:
                self._resolved.popitem(last=False)
        return resp

    def forget_resolved(self) -> None:
        with self._resolved_lock:
            self._resolved.clear()

    def ip_verdict(self, ip: str) -> str:
        """Kết nối đang mở tới IP này theo luật hiện tại: 'block', 'shared' (chung IP với trang được phép) hoặc 'allow'."""
        with self._resolved_lock:
            domains = set(self._resolved.get(ip, ()))
        if ip in self.always_allow_hosts or domains & self.always_allow_hosts:
            return "allow"
        pol = self.get_policy()
        rstate = self.get_runtime_state() if self.get_runtime_state else None
        if rstate and rstate.get("paused"):
            return "allow"
        results = [decide_domain(d, pol, self.catalog, runtime_state=rstate) for d in domains]
        if any(detail in ("nt6_exempt", "parent_exempt") for _, detail in results):
            return "allow"   # không bao giờ làm gián đoạn trang khẩn cấp, trường học (NT6)
        blocked = sum(action == "block" for action, _ in results)
        if not blocked:
            return "allow"
        return "block" if blocked == len(results) else "shared"

    def handle_packet(self, packet: bytes) -> bytes:
        parsed = parse_dns_question(packet)
        if not parsed:
            return packet
        qname, qtype, _qclass, q_end = parsed
        if qname in self.always_allow_hosts:
            return self._remember(qname, self._forward_upstream(packet)) or build_servfail(packet, q_end)
        pol = self.get_policy()
        rstate = self.get_runtime_state() if self.get_runtime_state else None
        if rstate and rstate.get("paused") and not match_domain_suffix(qname, DOH_ENDPOINTS):
            # Phụ huynh tạm nghỉ: không lọc và không ghi nhận. Điểm cuối DoH vẫn chặn, nếu không trình duyệt có thể
            # chuyển sang DNS mã hóa rồi tiếp tục bỏ qua bộ lọc sau khi hết giờ nghỉ.
            return self._remember(qname, self._forward_upstream(packet)) or build_servfail(packet, q_end)
        action, detail = decide_domain(qname, pol, self.catalog, runtime_state=rstate)
        sld = second_level_domain(qname)
        reportable = _is_reportable_domain(sld)

        if action == "block":
            if self.on_event and reportable:
                self.on_event("blocked_domain", sld, detail)
            if qtype in (1, 28, 65):
                print(f"[DNS] BLOCKED {qname} (qtype={qtype}) -> NXDOMAIN ({detail})")
            return build_nxdomain(packet, q_end)

        if action == "safesearch":
            if qtype == 1:  # A record -> trả IPv4 SafeSearch
                ip_str = SAFESEARCH_FALLBACK_IPS.get(detail, "216.239.38.120")
                if self.on_event and reportable:
                    self.on_event("domain_query", sld, "safesearch")
                return self._remember(qname, build_a_response(packet, q_end, ip_str, ttl=30))
            # Chặn bản ghi AAAA (28) / HTTPS (65) của SafeSearch để trình duyệt không đi vòng qua IPv6/QUIC
            return build_empty_noerror(packet, q_end)

        if self.on_event and qtype in (1, 28) and reportable:
            self.on_event("domain_query", sld, detail)
        return self._remember(qname, self._forward_upstream(packet)) or build_servfail(packet, q_end)

    def _forward_upstream_tcp(self, packet: bytes, host: str, port: int, timeout: float = 2.0) -> bytes | None:
        try:
            with socket.create_connection((host, port), timeout=timeout) as s:
                s.settimeout(timeout)
                s.sendall(struct.pack("!H", len(packet)) + packet)
                hdr = _recv_exact(s, 2)
                if not hdr:
                    return None
                resp_len = struct.unpack("!H", hdr)[0]
                if resp_len == 0:
                    return None
                return _recv_exact(s, resp_len)
        except OSError:
            return None

    def _forward_upstream(self, packet: bytes) -> bytes | None:
        upstreams = self._effective_upstreams()
        udp_timeout = 1.0 if len(upstreams) > 1 else 2.5
        for host, port in upstreams:
            data: bytes | None = None
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(udp_timeout)
                    s.connect((host, port))  # chỉ nhận gói từ đúng upstream
                    s.send(packet)
                    data = s.recv(65535)
                    if data[:2] != packet[:2]:
                        data = None
            except OSError:
                data = None
            if data:
                self._upstream_down_until.pop((host, port), None)
            else:
                self._upstream_down_until[(host, port)] = time.monotonic() + 30.0
            if data and len(data) >= 4 and (data[2] & 0x02):  # TC=1 -> thử lại qua TCP
                tcp_data = self._forward_upstream_tcp(packet, host, port)
                if tcp_data:
                    return clamp_dns_ttl(tcp_data, max_ttl=30)
            if data:
                return clamp_dns_ttl(data, max_ttl=30)
        # Mọi upstream đều im lặng qua UDP -> có thể mạng chặn UDP/53, thử TCP
        for host, port in upstreams:
            tcp_data = self._forward_upstream_tcp(packet, host, port, timeout=1.0)
            if tcp_data:
                return clamp_dns_ttl(tcp_data, max_ttl=30)
        return None

    def start(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((self.listen_host, self.listen_port))
        self._sock.settimeout(0.5)
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve_sock, args=(self._sock,), daemon=True)
        self._thread.start()

        actual_port = self.bound_port

        # Lắng nghe thêm TCP IPv4 trên cùng cổng để hỗ trợ truy vấn DNS-over-TCP của Windows/trình duyệt
        if actual_port > 0:
            try:
                ts = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                if sys.platform != "win32":
                    ts.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                ts.bind((self.listen_host, actual_port))
                ts.listen(32)
                ts.settimeout(0.5)
                self._tcp_sock = ts
                self._tcp_thread = threading.Thread(target=self._serve_tcp_sock, args=(ts,), daemon=True)
                self._tcp_thread.start()
            except OSError:
                if self.listen_port != 0:
                    raise
                self._tcp_sock = None

        # Lắng nghe thêm IPv6 loopback ::1 (UDP + TCP) trên cùng cổng để chặn truy vấn DNS qua IPv6 trên Windows
        if self.listen_host == "127.0.0.1" and actual_port > 0:
            try:
                s6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
                s6.bind(("::1", actual_port))
                s6.settimeout(0.5)
                self._sock6 = s6
                self._thread6 = threading.Thread(target=self._serve_sock, args=(s6,), daemon=True)
                self._thread6.start()
            except OSError:
                self._sock6 = None

            try:
                ts6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
                if sys.platform != "win32":
                    ts6.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                ts6.bind(("::1", actual_port))
                ts6.listen(32)
                ts6.settimeout(0.5)
                self._tcp_sock6 = ts6
                self._tcp_thread6 = threading.Thread(target=self._serve_tcp_sock, args=(ts6,), daemon=True)
                self._tcp_thread6.start()
            except OSError:
                self._tcp_sock6 = None

    def _serve(self):
        if self._sock is not None:
            self._serve_sock(self._sock)

    def _survive_socket_error(self, sock: socket.socket, err: OSError, first: bool) -> bool:
        """True nếu luồng lắng nghe phải chạy tiếp; chỉ dừng khi proxy đang tắt hoặc socket đã đóng.

        Windows báo WSAECONNRESET (10054) ở lần recvfrom kế tiếp khi client đóng cổng trước lúc nhận trả lời.
        Nếu luồng dừng vì lỗi đó, cả máy mất phân giải tên miền do DNS hệ thống vẫn trỏ về 127.0.0.1.
        """
        if self._stop.is_set() or sock.fileno() == -1:
            return False
        if isinstance(err, ConnectionResetError):
            return True
        if first:
            print(f"[DNS] Lỗi socket, tiếp tục lắng nghe: {err}")
        self._stop.wait(0.05)   # tránh chiếm CPU nếu lỗi lặp lại liên tục
        return True

    def _serve_sock(self, sock: socket.socket):
        failing = False
        while not self._stop.is_set():
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError as e:
                if not self._survive_socket_error(sock, e, first=not failing):
                    break
                failing = True
                continue
            failing = False
            threading.Thread(target=self._reply_sock, args=(sock, data, addr), daemon=True).start()

    def _serve_tcp_sock(self, sock: socket.socket):
        failing = False
        while not self._stop.is_set():
            try:
                conn, _addr = sock.accept()
            except socket.timeout:
                continue
            except OSError as e:
                if not self._survive_socket_error(sock, e, first=not failing):
                    break
                failing = True
                continue
            failing = False
            threading.Thread(target=self._handle_tcp_conn, args=(conn,), daemon=True).start()

    def _handle_tcp_conn(self, conn: socket.socket):
        with conn:
            conn.settimeout(3.0)
            try:
                while not self._stop.is_set():
                    hdr = _recv_exact(conn, 2)
                    if not hdr:
                        break
                    msg_len = struct.unpack("!H", hdr)[0]
                    if msg_len == 0:
                        break
                    data = _recv_exact(conn, msg_len)
                    if not data:
                        break
                    resp = self.handle_packet(data)
                    if resp:
                        conn.sendall(struct.pack("!H", len(resp)) + resp)
            except OSError:
                pass

    def _reply(self, data: bytes, addr):
        if self._sock is not None:
            self._reply_sock(self._sock, data, addr)

    def _reply_sock(self, sock: socket.socket, data: bytes, addr):
        resp = self.handle_packet(data)
        if resp:
            try:
                sock.sendto(resp, addr)
            except OSError:
                pass

    def stop(self):
        self._stop.set()
        for s in (self._sock, self._sock6, self._tcp_sock, self._tcp_sock6):
            if s:
                try:
                    s.close()
                except OSError:
                    pass
        for t in (self._thread, self._thread6, self._tcp_thread, self._tcp_thread6):
            if t:
                t.join(timeout=2.0)
        self._sock6 = None
        self._tcp_sock = None
        self._tcp_sock6 = None
        self._thread6 = None
        self._tcp_thread = None
        self._tcp_thread6 = None


def make_event_id() -> str:
    return secrets.token_hex(8)
