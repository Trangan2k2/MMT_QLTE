"""Cấu hình và hằng số bắt buộc (NT6, SafeSearch, DoH) cho OGK-Agent."""
import os
from pathlib import Path

DEFAULT_DATA_DIR = Path(os.getenv("OGK_AGENT_DIR", os.path.join(os.getenv("ProgramData", "."), "OpenGuardKids")))
DEFAULT_UPSTREAM_DNS = os.getenv("OGK_UPSTREAM_DNS", "1.1.1.1")
DEFAULT_SERVER_URL = os.getenv("OGK_SERVER_URL", "http://127.0.0.1:8000")
LOCAL_IPC_PORT = int(os.getenv("OGK_IPC_PORT", "47831"))
OFFLINE_EXPIRE_DAYS = int(os.getenv("OGK_OFFLINE_DAYS", "7"))
FAIL_MODE_ON_EXPIRE = os.getenv("OGK_EXPIRE_MODE", "fail-open")  # "fail-open" hoặc "fail-closed"

# NT6: Danh sách miễn chặn vĩnh viễn (cổng trường học, tổng đài 111, dịch vụ khẩn cấp)
PERMANENT_EXEMPT_DOMAINS = frozenset({
    "111.gov.vn",
    "chinhphu.vn",
    "moet.gov.vn",
    "bocongan.gov.vn",
    "moh.gov.vn",
    "edu.vn",
})

# F2: Danh sách điểm cuối DNS-over-HTTPS (DoH) phổ biến cần chặn để chống vượt DNS proxy
DOH_ENDPOINTS = frozenset({
    "dns.google",
    "dns.google.com",
    "cloudflare-dns.com",
    "mozilla.cloudflare-dns.com",
    "1dot1dot1dot1.cloudflare-dns.com",
    "one.one.one.one",
    "family.cloudflare-dns.com",
    "security.cloudflare-dns.com",
    "dns.quad9.net",
    "dns9.quad9.net",
    "dns10.quad9.net",
    "dns11.quad9.net",
    "doh.opendns.com",
    "dns.adguard.com",
    "dns.adguard-dns.com",
    "doh.cleanbrowsing.org",
    "dns.nextdns.io",
    "doh.dns.sb",
    "dns.alidns.com",
    "doh.pub",
    "dns.controld.com",
    "freedns.controld.com",
    "doh.mullvad.net",
    "dns.mullvad.net",
    "use-application-dns.net",
})

# Ánh xạ tên miền nền tảng -> các tên miền CDN/media đi kèm khi phụ huynh chặn thủ công
COMPANION_DOMAINS: dict[str, tuple[str, ...]] = {
    "youtube.com": ("googlevideo.com", "ytimg.com", "youtu.be", "youtube-nocookie.com", "ggpht.com"),
    "tiktok.com": ("tiktokcdn.com", "tiktokcdn-us.com", "tiktokv.com", "musical.ly", "byteoversea.com", "ibytedtos.com"),
    "facebook.com": ("fbcdn.net", "fbsbx.com", "fb.com", "facebook.net", "messenger.com"),
    "instagram.com": ("cdninstagram.com",),
    "twitter.com": ("twimg.com", "t.co", "x.com"),
    "x.com": ("twimg.com", "t.co", "twitter.com"),
    "roblox.com": ("rbxcdn.com", "robloxlabs.com"),
    "discord.com": ("discordapp.com", "discordapp.net", "discord.gg", "discord.media"),
    "netflix.com": ("nflxvideo.net", "nflxso.net", "nflximg.net", "nflxext.com"),
    "twitch.tv": ("ttvnw.net", "jtvnw.net"),
    "zalo.me": ("zaloapp.com", "zadn.vn"),
}

# F2: Ánh xạ SafeSearch / Restricted Mode theo tên miền
SAFESEARCH_CNAME_MAP = {
    "www.google.com": "forcesafesearch.google.com",
    "google.com": "forcesafesearch.google.com",
    "www.google.com.vn": "forcesafesearch.google.com",
    "google.com.vn": "forcesafesearch.google.com",
    "www.bing.com": "strict.bing.com",
    "bing.com": "strict.bing.com",
    "www.youtube.com": "restrict.youtube.com",
    "m.youtube.com": "restrict.youtube.com",
    "youtube.com": "restrict.youtube.com",
}

# IP tĩnh an toàn dự phòng khi không phân giải được CNAME SafeSearch
SAFESEARCH_FALLBACK_IPS = {
    "forcesafesearch.google.com": "216.239.38.120",
    "strict.bing.com": "204.79.197.220",
    "restrict.youtube.com": "216.239.38.120",
}


def second_level_domain(domain: str) -> str:
    """Rút gọn về tên miền cấp hai (NT2: không lưu subdomain chi tiết hay URL)."""
    parts = [p for p in domain.strip(".").lower().split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    # Đuôi quốc gia 2 tầng (com.vn, co.uk, com.au...): giữ 3 nhãn để không rút gọn thành cả vùng "co.uk"
    if len(parts[-1]) == 2 and parts[-2] in {"com", "co", "edu", "gov", "org", "net", "ac"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])
