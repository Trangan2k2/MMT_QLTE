#!/usr/bin/env bash
# Chạy agent trên máy của bé bằng đúng 1 lệnh: ./agent_setup.sh
# Tự cập nhật code, chuẩn bị .venv, tắt bản agent cũ rồi mở bản mới. Giữ nguyên ghép đôi.
#
#   ./agent_setup.sh                       chạy như thường ngày
#   ./agent_setup.sh --new                 xóa phiên cũ, ghép đôi lại từ đầu
#   ./agent_setup.sh --branch fix/abc      chuyển sang nhánh fix/abc rồi chạy
#   ./agent_setup.sh --no-update           không lấy code mới
#   ./agent_setup.sh --server http://...   các cờ khác chuyển thẳng cho agent.start
set -euo pipefail

die() {
    echo "Lỗi: $*" >&2
    exit 1
}

# Mở bằng cách bấm đúp thì cửa sổ đóng ngay khi script dừng: giữ lại để đọc được lỗi
hold_on_error() {
    local code=$?
    if [ "$code" -ne 0 ] && [ -t 0 ]; then
        read -rp "Có lỗi (mã $code). Nhấn Enter để đóng..." _ || true
    fi
}

is_python_ok() {
    "$@" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1
}

update_code() {
    if ! git rev-parse --git-dir >/dev/null 2>&1; then
        echo "Cảnh báo: thư mục này không phải kho Git, bỏ qua bước cập nhật code."
        return 0
    fi
    if [ -n "$BRANCH" ]; then
        git fetch --prune || echo "Cảnh báo: không tải được danh sách nhánh từ GitHub."
        git switch "$BRANCH" || die "không chuyển được sang nhánh $BRANCH."
    fi
    echo ">>> Đang cập nhật code..."
    git pull --ff-only \
        || echo "CẢNH BÁO: chưa lấy được code mới, sẽ chạy bản đang có trên máy. Nếu nhánh đã gộp và bị xóa, chạy: ./agent_setup.sh --branch main"
}

prepare_venv() {
    if [ -x .venv/Scripts/python.exe ]; then
        PY=.venv/Scripts/python.exe
    elif [ -x .venv/bin/python ]; then
        PY=.venv/bin/python
    else
        echo ">>> Lần đầu chạy: đang tạo môi trường .venv..."
        if is_python_ok python; then python -m venv .venv
        elif is_python_ok python3; then python3 -m venv .venv
        elif is_python_ok py -3; then py -3 -m venv .venv
        else die "chưa cài Python 3.11 trở lên hoặc chưa thêm vào PATH."
        fi
        if [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe; else PY=.venv/bin/python; fi
    fi

    # Chỉ cài lại thư viện khi agent/requirements.txt thay đổi
    local want stamp=.venv/.ogk_agent_deps
    want=$(cksum < agent/requirements.txt)
    if [ "$(cat "$stamp" 2>/dev/null || true)" != "$want" ]; then
        echo ">>> Đang cài thư viện..."
        "$PY" -m pip install --disable-pip-version-check -r agent/requirements.txt \
            || die "không cài được thư viện, hãy kiểm tra mạng rồi chạy lại."
        echo "$want" > "$stamp"
    fi
}

service_running() {
    command -v sc.exe >/dev/null 2>&1 && sc.exe query OGKService 2>/dev/null | grep -q RUNNING
}

# Dừng hoặc khởi động lại service cần quyền Administrator nên sẽ hiện hộp thoại UAC
service_action() {
    OGK_PS1="$(cygpath -w "$PWD/scripts/ogk_service.ps1")" OGK_ACTION="$1" powershell.exe -NoProfile -Command '
        $ErrorActionPreference = "Stop"
        $a = "-NoProfile -ExecutionPolicy Bypass -File `"{0}`" -Action {1}" -f $env:OGK_PS1, $env:OGK_ACTION
        $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList $a
        exit $p.ExitCode'
}

main() {
    cd "$(dirname "${BASH_SOURCE[0]}")"
    trap hold_on_error EXIT

    local original=("$@") pass=() update=1 fresh=0 before
    BRANCH=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --new) fresh=1 ;;
            --no-update) update=0 ;;
            --branch)
                [ $# -ge 2 ] || die "--branch cần tên nhánh."
                BRANCH=$2
                shift ;;
            -h|--help)
                sed -n '2,9s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"
                return 0 ;;
            *) pass+=("$1") ;;
        esac
        shift
    done

    if [ "$update" -eq 1 ] && [ -z "${OGK_SETUP_UPDATED:-}" ]; then
        before=$(cksum < agent_setup.sh)
        update_code
        if [ "$(cksum < agent_setup.sh)" != "$before" ]; then   # chính script này vừa được cập nhật
            OGK_SETUP_UPDATED=1 exec bash ./agent_setup.sh ${original[@]+"${original[@]}"}
        fi
    fi
    echo ">>> Phiên bản: $(git log -1 --format='%h %s' 2>/dev/null || echo 'không rõ') (nhánh $(git branch --show-current 2>/dev/null || true))"

    prepare_venv

    if service_running; then
        if [ "$fresh" -eq 0 ] && [ ${#pass[@]} -eq 0 ]; then
            echo ">>> Agent đang chạy dạng service: khởi động lại OGKService (bấm Yes ở hộp thoại UAC)..."
            service_action restart || die "chưa khởi động lại được OGKService."
            echo ">>> Xong. Biểu tượng khay sẽ tự hiện sau khoảng 30 giây."
            return 0
        fi
        echo ">>> Đang dừng OGKService để chạy agent trực tiếp (bấm Yes ở hộp thoại UAC)..."
        service_action stop || die "chưa dừng được OGKService."
    fi

    if [ "$fresh" -eq 1 ]; then pass=(--re-enroll ${pass[@]+"${pass[@]}"}); fi
    echo ">>> Đang mở agent (bấm Yes ở hộp thoại UAC nếu có)..."
    "$PY" -m agent.start --restart ${pass[@]+"${pass[@]}"}
}

# Bash phải đọc xong cả tệp trước khi chạy, vì git pull có thể ghi đè chính tệp này
main "$@"; exit $?
