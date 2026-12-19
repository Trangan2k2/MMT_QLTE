"""Công cụ CLI & hộp thoại GUI tính mã băm SHA-256 cho file thực thi (.exe)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Sequence

from agent.app_controller import file_sha256


def hash_file(path: str) -> dict[str, str]:
    """Kiểm tra đường dẫn hợp lệ và trả về thông tin {path, exe, sha256}."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Không tìm thấy file: {path}")
    if os.path.isdir(path):
        raise IsADirectoryError(f"Đường dẫn là thư mục, không phải file: {path}")
    if not os.path.isfile(path):
        raise ValueError(f"Đường dẫn không phải file thường: {path}")
    return {
        "path": path,
        "exe": os.path.basename(path),
        "sha256": file_sha256(path).lower(),
    }


def format_results(results: list[dict[str, str]], *, as_json: bool = False, raw: bool = False) -> str:
    if raw:
        return "\n".join(r["sha256"] for r in results)
    if as_json:
        payload = results[0] if len(results) == 1 else results
        return json.dumps(payload, ensure_ascii=False, indent=2)
    lines = []
    for r in results:
        lines.append(f"{r['exe']}: {r['sha256']}  ({r['path']})")
    return "\n".join(lines)


def pick_file_and_hash() -> dict[str, str] | None:
    """Mở hộp thoại chọn file .exe bằng tkinter, tính SHA-256, copy clipboard và thông báo."""
    import tkinter as tk
    from tkinter import filedialog, messagebox

    root = tk.Tk()
    root.withdraw()
    try:
        selected = filedialog.askopenfilename(
            title="Chọn file .exe để tính SHA-256",
            filetypes=[("Executable files", "*.exe"), ("All files", "*.*")],
        )
        if not selected:
            return None
        info = hash_file(selected)
        copied = False
        try:
            root.clipboard_clear()
            root.clipboard_append(info["sha256"])
            root.update()
            copied = True
        except Exception:
            copied = False
        msg = (
            f"File: {info['exe']}\n"
            f"Đường dẫn: {info['path']}\n"
            f"SHA-256:\n{info['sha256']}"
        )
        if copied:
            msg += "\n\n(Đã sao chép mã SHA-256 vào clipboard.)"
        try:
            messagebox.showinfo("OpenGuardKids — SHA-256", msg)
        except Exception:
            pass
        return info
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m agent.hash_tool",
        description="Tính mã băm SHA-256 cho file .exe (hỗ trợ CLI và hộp thoại GUI --pick).",
    )
    parser.add_argument("paths", nargs="*", help="Đường dẫn một hoặc nhiều file .exe.")
    parser.add_argument("--pick", action="store_true", help="Mở hộp thoại chọn file .exe bằng GUI (tkinter).")
    fmt = parser.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="Xuất kết quả dạng JSON (path, exe, sha256).")
    fmt.add_argument("--raw", action="store_true", help="Chỉ xuất chuỗi 64 ký tự hex SHA-256 trên mỗi dòng.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    results: list[dict[str, str]] = []
    exit_code = 0

    if args.pick:
        try:
            info = pick_file_and_hash()
        except ImportError as exc:
            print(f"Lỗi: Không có tkinter để mở hộp thoại chọn file ({exc}).", file=sys.stderr)
            return 1
        except (OSError, ValueError) as exc:
            print(f"Lỗi: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"Lỗi khi mở hộp thoại chọn file: {exc}", file=sys.stderr)
            return 1
        if info is None:
            print("Đã hủy chọn file.", file=sys.stderr)
            return 0
        results.append(info)
    elif not args.paths:
        parser.print_usage(sys.stderr)
        print("Lỗi: Vui lòng truyền đường dẫn file hoặc dùng --pick.", file=sys.stderr)
        return 2

    for path in args.paths:
        try:
            results.append(hash_file(path))
        except (OSError, ValueError) as exc:
            print(f"Lỗi: {exc}", file=sys.stderr)
            exit_code = 1

    if results:
        print(format_results(results, as_json=args.json, raw=args.raw))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
