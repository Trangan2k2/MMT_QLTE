#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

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

# 5. Reset sạch database cục bộ của Agent như mới mỗi lần chạy (giữ lại dns_backup.json để không hỏng rollback DNS)
echo ">>> Đang xóa dữ liệu Agent cũ (agent_data & ProgramData/OpenGuardKids/agent.db*)..."
rm -rf ./agent_data
if [ -d "/c/ProgramData/OpenGuardKids" ]; then
    rm -f /c/ProgramData/OpenGuardKids/agent.db /c/ProgramData/OpenGuardKids/agent.db-wal /c/ProgramData/OpenGuardKids/agent.db-shm 2>/dev/null \
        || echo "Không có quyền xóa dữ liệu trong ProgramData, --re-enroll bên dưới sẽ xóa phiên cũ sau khi có quyền Administrator."
fi

# 6. Khởi chạy Agent (luôn hỏi lại mã ghép đôi 8 ký tự mới)
echo ">>> Đang khởi chạy Agent..."
python -m agent.start --re-enroll "$@"
