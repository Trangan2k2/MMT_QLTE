#!/usr/bin/env bash
# Kiểm thử ca A3 (lọc DNS không làm mất mạng, đóng agent thì dọn sạch).
#
# Cách chạy:
#   ./scripts/test_a3.sh                          # mặc định: tự dò server đã ghép đôi, theo dõi 5 phút
#   ./scripts/test_a3.sh http://IP_MAY_A:8000     # chỉ định server
#   ./scripts/test_a3.sh http://IP_MAY_A:8000 2   # theo dõi 2 phút
#
# - Trên Windows (Git Bash / MSYS2 / Cygwin): tự gọi scripts/test_a3.ps1 qua PowerShell.
# - Trên Linux / macOS: chạy trực tiếp với agent.start và kiểm tra DNS proxy cục bộ.
set -uo pipefail

SERVER="${1:-}"
MINUTES="${2:-5}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
IPC_PORT=47831
LOG_PATH="$ROOT_DIR/a3_ket_qua_$(date +%Y%m%d_%H%M%S).txt"

# Nếu chạy trên Git Bash / MSYS2 / Cygwin -> chuyển sang scripts/test_a3.ps1
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    PS_SCRIPT="$SCRIPT_DIR/test_a3.ps1"
    if command -v cygpath >/dev/null 2>&1; then
      PS_SCRIPT="$(cygpath -w "$PS_SCRIPT")"
    fi
    ARGS=(-ExecutionPolicy Bypass -File "$PS_SCRIPT" -Minutes "$MINUTES")
    if [ -n "$SERVER" ]; then
      ARGS+=(-Server "$SERVER")
    fi
    exec powershell.exe "${ARGS[@]}"
    ;;
esac

# --- Linux / macOS ---
exec > >(tee -a "$LOG_PATH") 2>&1

PASS=0
FAIL=0
AGENT_PID=""
ALLOWED_SITES=("vnexpress.net" "wikipedia.org")
BLOCKED_SITE="youtube.com"
RESULTS=()

add_result() {
  local name="$1" ok="$2" detail="${3:-}"
  if [ "$ok" = "1" ]; then
    PASS=$((PASS + 1))
    RESULTS+=("ĐẠT   $name")
    printf '\033[32m[ĐẠT ]\033[0m %s %s\n' "$name" "$detail"
  else
    FAIL=$((FAIL + 1))
    RESULTS+=("HỎNG  $name")
    printf '\033[31m[HỎNG]\033[0m %s %s\n' "$name" "$detail"
  fi
}

# Chọn python trong .venv nếu có
if [ -x "$ROOT_DIR/.venv/bin/python" ]; then
  PY="$ROOT_DIR/.venv/bin/python"
else
  PY="$(command -v python3 || command -v python)"
fi

detect_dns_port() {
  "$PY" - <<'PYEOF'
import socket
for p in (53, 15353, 15354, 15355):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.5)
        q = bytearray([0x4F, 0x47, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0])
        for lbl in "vnexpress.net".split("."):
            q.append(len(lbl)); q.extend(lbl.encode())
        q.extend([0, 0, 1, 0, 1])
        s.sendto(q, ("127.0.0.1", p))
        data, _ = s.recvfrom(2048)
        s.close()
        if len(data) >= 4:
            print(p)
            break
    except Exception:
        pass
PYEOF
}

proxy_answer() {
  local name="$1" port="$2"
  "$PY" - "$name" "$port" <<'PYEOF'
import socket, sys
name, port = sys.argv[1], int(sys.argv[2])
q = bytearray([0x4F, 0x47, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0])
for lbl in name.split("."):
    q.append(len(lbl)); q.extend(lbl.encode())
q.extend([0, 0, 1, 0, 1])
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.settimeout(8.0)
try:
    s.sendto(q, ("127.0.0.1", port))
    data, _ = s.recvfrom(2048)
    rcode = data[3] & 0x0F
    print({0: "OK", 2: "SERVFAIL", 3: "NXDOMAIN"}.get(rcode, f"RCODE{rcode}"))
except Exception:
    print("TIMEOUT")
finally:
    s.close()
PYEOF
}

send_abandoned_queries() {
  local port="$1" count="${2:-20}"
  "$PY" - "$port" "$count" <<'PYEOF'
import socket, sys
port, count = int(sys.argv[1]), int(sys.argv[2])
q = bytearray([0x4F, 0x47, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0])
for lbl in "vnexpress.net".split("."):
    q.append(len(lbl)); q.extend(lbl.encode())
q.extend([0, 0, 1, 0, 1])
for _ in range(count):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.sendto(q, ("127.0.0.1", port))
    finally:
        s.close()
PYEOF
}

test_system_dns() {
  "$PY" - <<'PYEOF'
import socket, sys
for site in ("vnexpress.net", "wikipedia.org"):
    try:
        socket.getaddrinfo(site, 80, socket.AF_INET)
    except Exception:
        sys.exit(1)
sys.exit(0)
PYEOF
}

cleanup() {
  if [ -n "$AGENT_PID" ] && kill -0 "$AGENT_PID" 2>/dev/null; then
    kill "$AGENT_PID" 2>/dev/null || true
    for _ in $(seq 1 10); do
      kill -0 "$AGENT_PID" 2>/dev/null || break
      sleep 1
    done
    kill -9 "$AGENT_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

echo
echo "=== 1. Kiểm tra mã nguồn và mạng trước khi bật agent ==="
if grep -q "_survive_socket_error" "$ROOT_DIR/agent/dns_proxy.py"; then
  add_result "Máy này đang dùng mã đã sửa" 1
else
  add_result "Máy này đang dùng mã đã sửa" 0
fi

if test_system_dns; then
  add_result "Có mạng trước khi bật agent" 1
else
  add_result "Có mạng trước khi bật agent" 0
fi

if [ "$FAIL" -gt 0 ]; then
  echo "Dừng: hãy cập nhật mã mới hoặc kiểm tra mạng trước rồi chạy lại."
  exit 1
fi

echo
echo "=== 2. Bật agent ==="
CMD=("$PY" -u -m agent.start --no-gui)
if [ -n "$SERVER" ]; then
  CMD+=(--server "$SERVER")
fi
echo "Đang chạy: ${CMD[*]}"
(cd "$ROOT_DIR" && "${CMD[@]}") >"$ROOT_DIR/a3_agent.log" 2>&1 &
AGENT_PID=$!

echo "[LÀM] Đang chờ DNS proxy của agent lên (tối đa 60 giây). Xem log tại a3_agent.log nếu cần."
DNS_PORT=""
for _ in $(seq 1 30); do
  if ! kill -0 "$AGENT_PID" 2>/dev/null; then
    break
  fi
  DNS_PORT="$(detect_dns_port)"
  if [ -n "$DNS_PORT" ]; then
    break
  fi
  sleep 2
done

if [ -n "$DNS_PORT" ]; then
  add_result "Agent đã mở DNS proxy cục bộ (127.0.0.1:$DNS_PORT)" 1
else
  add_result "Agent đã mở DNS proxy cục bộ" 0 "(xem $ROOT_DIR/a3_agent.log)"
  exit 1
fi

echo
echo "=== 3. Kiểm tra lọc DNS ==="
for site in "${ALLOWED_SITES[@]}"; do
  ans="$(proxy_answer "$site" "$DNS_PORT")"
  if [ "$ans" = "OK" ]; then
    add_result "$site mở được" 1 "(proxy trả: $ans)"
  else
    add_result "$site mở được" 0 "(proxy trả: $ans)"
  fi
done

ans="$(proxy_answer "$BLOCKED_SITE" "$DNS_PORT")"
if [ "$ans" = "NXDOMAIN" ]; then
  add_result "$BLOCKED_SITE bị chặn" 1 "(proxy trả: $ans)"
else
  add_result "$BLOCKED_SITE bị chặn" 0 "(proxy trả: $ans)"
fi

echo
echo "=== 4. Gây tải UDP đóng sớm và theo dõi $MINUTES phút ==="
END_TS=$(( $(date +%s) + MINUTES * 60 ))
FAILURE=""
while [ "$(date +%s)" -lt "$END_TS" ]; do
  send_abandoned_queries "$DNS_PORT" 20
  sleep 3
  for site in "${ALLOWED_SITES[@]}"; do
    ans="$(proxy_answer "$site" "$DNS_PORT")"
    if [ "$ans" != "OK" ]; then
      FAILURE="$site -> $ans lúc $(date +%H:%M:%S)"
      break
    fi
  done
  if [ -z "$FAILURE" ] && ! test_system_dns; then
    FAILURE="Hệ thống không phân giải được tên miền lúc $(date +%H:%M:%S)"
  fi
  if [ -n "$FAILURE" ]; then
    break
  fi
  echo "  $(date +%H:%M:%S) vẫn bình thường (port $DNS_PORT)"
  sleep 12
done

if [ -z "$FAILURE" ]; then
  add_result "Mạng không chết khi agent đang chạy" 1
else
  add_result "Mạng không chết khi agent đang chạy" 0 "$FAILURE"
fi

echo
echo "=== 5. Đóng agent ==="
cleanup
AGENT_PID=""
sleep 2
if [ -z "$(detect_dns_port)" ]; then
  add_result "Agent đã tắt hẳn (cổng DNS đã giải phóng)" 1
else
  add_result "Agent đã tắt hẳn (cổng DNS đã giải phóng)" 0
fi

if test_system_dns; then
  add_result "Có mạng sau khi đóng agent" 1
else
  add_result "Có mạng sau khi đóng agent" 0
fi

echo
echo "=== TỔNG KẾT ==="
for r in "${RESULTS[@]}"; do
  echo "  $r"
done
echo "Kết quả đã lưu: $LOG_PATH"
if [ "$FAIL" -eq 0 ]; then
  echo "A3 (phần DNS proxy / chịu lỗi): ĐẠT"
  exit 0
else
  echo "A3: KHÔNG ĐẠT ($FAIL mục hỏng)"
  exit 1
fi
