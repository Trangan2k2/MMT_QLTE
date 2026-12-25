#!/usr/bin/env bash
set -e

# 1. Cập nhật code mới nhất (nếu đang ở trong repo Git)
if [ -d ".git" ]; then
    echo ">>> Đang cập nhật code mới..."
    git pull
else
    echo "Lỗi: Hãy mở Git Bash ở đúng bên trong thư mục MMT_QLTE."
    exit 1
fi

# 2. Tìm lệnh Python trên Windows (Git Bash)
PY_CMD="python"
if ! command -v "$PY_CMD" >/dev/null 2>&1; then
    PY_CMD="python3"
fi
if ! command -v "$PY_CMD" >/dev/null 2>&1; then
    echo "Lỗi: Chưa cài Python 3.11+ hoặc chưa thêm vào PATH."
    exit 1
fi

# 3. Tạo và kích hoạt .venv
if [ ! -d ".venv" ]; then
    echo ">>> Đang tạo môi trường ảo .venv..."
    "$PY_CMD" -m venv .venv
fi

echo ">>> Đang kích hoạt .venv..."
source .venv/Scripts/activate

# 4. Cài đặt thư viện cho Agent
echo ">>> Đang cài đặt dependencies từ agent/requirements.txt..."
python -m pip install --upgrade pip
pip install -r agent/requirements.txt

# 5. Khởi chạy Agent
echo ">>> Đang khởi chạy Agent..."
python -m agent.start
