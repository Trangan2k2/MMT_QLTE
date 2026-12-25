#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

RESET_KEY=0
SEED_DEMO=0
for arg in "$@"; do
    case "$arg" in
        --reset-key) RESET_KEY=1 ;;
        --seed) SEED_DEMO=1 ;;
    esac
done

# 1. Cập nhật code mới nhất (nếu đang ở trong repo Git)
if [ -d ".git" ]; then
    echo ">>> Đang cập nhật code mới..."
    git pull
else
    echo "Cảnh báo: Không tìm thấy .git — bỏ qua git pull."
fi

# 2. Tìm lệnh Python trên Linux
PY_CMD="python3"
if ! command -v "$PY_CMD" >/dev/null 2>&1; then
    PY_CMD="python"
fi
if ! command -v "$PY_CMD" >/dev/null 2>&1; then
    echo "Lỗi: Chưa cài Python 3.11+."
    exit 1
fi

# 3. Tạo và kích hoạt .venv
if [ ! -d ".venv" ]; then
    echo ">>> Đang tạo môi trường ảo .venv..."
    "$PY_CMD" -m venv .venv
fi

echo ">>> Đang kích hoạt .venv..."
source .venv/bin/activate

# 4. Cài đặt thư viện cho Server
echo ">>> Đang cài đặt dependencies từ requirements.txt..."
python -m pip install --upgrade pip
pip install -r requirements.txt

# 5. Reset sạch database Server như mới mỗi lần chạy
echo ">>> Đang xóa dữ liệu cũ (ogk.db*)..."
rm -f ogk.db ogk.db-wal ogk.db-shm
if [ "$RESET_KEY" -eq 1 ]; then
    echo ">>> Đang xóa khóa ký cũ (ogk_ed25519.pem)..."
    rm -f ogk_ed25519.pem
fi

if [ "$SEED_DEMO" -eq 1 ]; then
    echo ">>> Đang nạp dữ liệu mẫu (scripts/seed_demo.py)..."
    python scripts/seed_demo.py
fi

# 6. Hiển thị địa chỉ IP LAN và khởi chạy Server
LAN_IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo ">>> Khởi chạy Server tại http://localhost:8000"
if [ -n "$LAN_IP" ]; then
    echo ">>> Địa chỉ LAN cho máy trẻ: http://${LAN_IP}:8000"
fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
