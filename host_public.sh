#!/usr/bin/env bash
# Mở Server ra Internet qua HTTPS để cha mẹ quản lý từ mọi nơi (4G, cơ quan...), không cần mở cổng modem.
#   ./host_public.sh                          Tailscale Funnel: địa chỉ cố định (khuyến nghị)
#   ./host_public.sh --cloudflare             Cloudflare Quick Tunnel: không cần tài khoản, địa chỉ ĐỔI mỗi lần chạy
#   ./host_public.sh --url https://ten.mien   Đã có sẵn reverse proxy/tunnel riêng trỏ về cổng nội bộ
# Khác với host_setup.sh: KHÔNG xóa CSDL, nên tài khoản và ghép đôi được giữ giữa các lần chạy.
set -euo pipefail
cd "$(dirname "$0")"

MODE=tailscale
PUBLIC_URL=""
PORT="${OGK_PORT:-8000}"
while [ $# -gt 0 ]; do
    case "$1" in
        --cloudflare) MODE=cloudflare ;;
        --url) MODE=url; PUBLIC_URL="${2:-}"; shift ;;
        *) echo "Tham số không hợp lệ: $1"; exit 1 ;;
    esac
    shift
done
if [ "$MODE" = url ] && [[ "$PUBLIC_URL" != https://* ]]; then
    echo "Lỗi: --url cần địa chỉ bắt đầu bằng https://"; exit 1
fi

if [ ! -d .venv ]; then
    python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt

if python -c "import socket,sys; s=socket.socket(); sys.exit(s.connect_ex(('127.0.0.1', $PORT)))"; then
    echo "Lỗi: cổng $PORT đang được dùng. Hãy tắt Server đang chạy (ví dụ host_setup.sh) rồi thử lại."; exit 1
fi

if [ "$MODE" = tailscale ]; then
    command -v tailscale >/dev/null || { echo "Lỗi: chưa cài Tailscale (https://tailscale.com/download)."; exit 1; }
    tailscale status >/dev/null 2>&1 || { echo "Lỗi: Tailscale chưa kết nối. Chạy: sudo tailscale up"; exit 1; }
    DNS_NAME=$(tailscale status --json | python -c "import json,sys; print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))")
    PUBLIC_URL="https://$DNS_NAME"
elif [ "$MODE" = cloudflare ]; then
    command -v cloudflared >/dev/null || { echo "Lỗi: chưa cài cloudflared."; exit 1; }
fi

export OGK_SECURE=1          # cookie Secure + đọc IP thật do tunnel chuyển tới
export OGK_REGISTER=closed   # người lạ trên Internet không tự tạo tài khoản được
if [ -n "$PUBLIC_URL" ]; then export OGK_PUBLIC_URL="$PUBLIC_URL"; fi
python scripts/create_parent.py --if-none

PIDS=()
cleanup() { trap - EXIT; [ ${#PIDS[@]} -eq 0 ] || kill "${PIDS[@]}" 2>/dev/null || true; wait || true; }
trap cleanup EXIT
trap 'exit 130' INT TERM

# Chỉ nghe trên 127.0.0.1: mọi truy cập từ ngoài đều phải qua tunnel HTTPS
uvicorn app.main:app --host 127.0.0.1 --port "$PORT" & PIDS+=($!)
for _ in $(seq 50); do
    if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$PORT/healthz', timeout=1)" 2>/dev/null; then break; fi
    kill -0 "${PIDS[0]}" 2>/dev/null || { echo "Lỗi: Server không khởi động được."; exit 1; }
    sleep 0.2
done

case "$MODE" in
    tailscale)
        echo ">>> Nếu báo thiếu quyền, chạy một lần: sudo tailscale set --operator=$USER"
        tailscale funnel "$PORT" & PIDS+=($!) ;;
    cloudflare)
        echo ">>> Địa chỉ công khai là dòng https://....trycloudflare.com bên dưới (đổi mỗi lần chạy):"
        cloudflared tunnel --url "http://127.0.0.1:$PORT" & PIDS+=($!) ;;
esac
if [ -n "$PUBLIC_URL" ]; then
    echo ">>> Cha mẹ mở ở bất cứ đâu:  $PUBLIC_URL"
    echo ">>> Trên máy của bé:         python -m agent.start --server $PUBLIC_URL"
fi
wait -n   # server hoặc tunnel dừng thì dừng cả hai
