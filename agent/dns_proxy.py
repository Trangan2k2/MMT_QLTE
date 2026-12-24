"""DNS Proxy cục bộ (127.0.0.1:53) lọc tên miền theo danh mục, hạn mức limit, SafeSearch, DoH và NT6."""
import json
import secrets
import socket
import struct
import threading
from pathlib import Path
from typing import Callable

from .config import (
    DEFAULT_UPSTREAM_DNS,
    DOH_ENDPOINTS,
    PERMANENT_EXEMPT_DOMAINS,
    SAFESEARCH_CNAME_MAP,
    SAFESEARCH_FALLBACK_IPS,
    second_level_domain,
)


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
    exempt = {x.lower().strip(".") for x in policy.get("exempt", []) if x}
    if match_domain_suffix(d, exempt):
        return "allow", "parent_exempt"

    # 2. F2: Chặn các điểm cuối DNS-over-HTTPS (DoH)
    if match_domain_suffix(d, DOH_ENDPOINTS):
        return "block", "doh_endpoint"

    # 2.5. Danh sách tên miền chặn thủ công của phụ huynh
    custom_block = {x.lower().strip(".") for x in policy.get("custom_block", []) if x}
    if match_domain_suffix(d, custom_block):
        return "block", "parent_block"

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
    ):
        self.get_policy = get_policy
        self.catalog = catalog if catalog is not None else load_catalog()
        self.on_event = on_event
        self.get_runtime_state = get_runtime_state
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.upstream_host = upstream_host
        self.upstream_port = upstream_port
        self._sock: socket.socket | None = None
        self._sock6: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._thread6: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        return self._sock.getsockname()[1] if self._sock else self.listen_port

    def handle_packet(self, packet: bytes) -> bytes:
        parsed = parse_dns_question(packet)
        if not parsed:
            return packet
        qname, qtype, _qclass, q_end = parsed
        pol = self.get_policy()
        rstate = self.get_runtime_state() if self.get_runtime_state else None
        action, detail = decide_domain(qname, pol, self.catalog, runtime_state=rstate)
        sld = second_level_domain(qname)

        if action == "block":
            if self.on_event:
                self.on_event("blocked_domain", sld, detail)
            return build_nxdomain(packet, q_end)

        if action == "safesearch":
            if qtype == 1:  # A record -> trả IPv4 SafeSearch
                ip_str = SAFESEARCH_FALLBACK_IPS.get(detail, "216.239.38.120")
                if self.on_event:
                    self.on_event("domain_query", sld, "safesearch")
                return build_a_response(packet, q_end, ip_str, ttl=120)
            # Chặn bản ghi AAAA (28) / HTTPS (65) của SafeSearch để trình duyệt không đi vòng qua IPv6/QUIC
            return build_empty_noerror(packet, q_end)

        if self.on_event and qtype in (1, 28):
            self.on_event("domain_query", sld, detail)
        return self._forward_upstream(packet) or build_nxdomain(packet, q_end)

    def _forward_upstream(self, packet: bytes) -> bytes | None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2.5)
                s.sendto(packet, (self.upstream_host, self.upstream_port))
                data, _ = s.recvfrom(4096)
                return data
        except OSError:
            return None

    def start(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((self.listen_host, self.listen_port))
        self._sock.settimeout(0.5)
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve_sock, args=(self._sock,), daemon=True)
        self._thread.start()

        # Lắng nghe thêm IPv6 loopback ::1 trên cùng cổng để chặn truy vấn DNS qua IPv6 trên Windows
        if self.listen_host == "127.0.0.1" and self.bound_port > 0:
            try:
                s6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
                s6.bind(("::1", self.bound_port))
                s6.settimeout(0.5)
                self._sock6 = s6
                self._thread6 = threading.Thread(target=self._serve_sock, args=(s6,), daemon=True)
                self._thread6.start()
            except OSError:
                self._sock6 = None

    def _serve(self):
        if self._sock is not None:
            self._serve_sock(self._sock)

    def _serve_sock(self, sock: socket.socket):
        while not self._stop.is_set():
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._reply_sock, args=(sock, data, addr), daemon=True).start()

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
        for s in (self._sock, self._sock6):
            if s:
                try:
                    s.close()
                except OSError:
                    pass
        for t in (self._thread, self._thread6):
            if t:
                t.join(timeout=2.0)
        self._sock6 = None
        self._thread6 = None


def make_event_id() -> str:
    return secrets.token_hex(8)
