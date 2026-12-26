"""Trang bấm nút để ghi kết quả kiểm thử, lưu thẳng vào docs/Kịch bản kiểm thử chức năng OGK.md.

Chạy:  python scripts/kiem_thu.py     (chỉ cần Python, không cần cài thư viện; Ctrl+C để dừng)
"""
import argparse
import html
import json
import os
import re
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_MD = Path(__file__).resolve().parent.parent / "docs" / "Kịch bản kiểm thử chức năng OGK.md"
STATUSES = ("Đạt", "Không đạt", "Chưa thử")
NOTE_SEP = " — "
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_INLINE_RESULT = re.compile(r"^(.*Kết quả: )(.*)$")
_CHECKBOX = re.compile(r"^(- \[)([ x])(\] .*)$")
_lock = threading.Lock()


def split_status(value: str) -> tuple[str, str]:
    """'Không đạt — mất mạng' -> ('Không đạt', 'mất mạng'); ô trống coi là chưa thử."""
    value = value.strip()
    for st in STATUSES:
        if value == st:
            return st, ""
        if value.startswith(st + NOTE_SEP):
            return st, value[len(st + NOTE_SEP):]
    return "Chưa thử", value


def split_line(line: str) -> tuple[str, str, str] | None:
    """Tách dòng ghi được kết quả thành (phần đầu, giá trị, phần cuối); None nếu dòng không có chỗ ghi."""
    if line.startswith("|"):
        cuts = [m.start() for m in _CELL_SPLIT.finditer(line)]
        if len(cuts) < 3:
            return None
        return line[:cuts[-2] + 1], line[cuts[-2] + 1:cuts[-1]].strip(), line[cuts[-1]:]
    m = _CHECKBOX.match(line)
    if m:
        return m.group(1), m.group(2), m.group(3)
    m = _INLINE_RESULT.match(line)
    return (m.group(1), m.group(2), "") if m else None


def save_result(path: Path, line_no: int, head: str, value: str) -> bool:
    """Chỉ thay ô kết quả ở đúng dòng; False nếu dòng đó đã bị sửa ở nơi khác từ lúc mở trang."""
    with _lock:
        lines = path.read_bytes().decode("utf-8").split("\n")
        if not 0 <= line_no < len(lines):
            return False
        raw = lines[line_no]
        eol = "\r" if raw.endswith("\r") else ""
        parts = split_line(raw.removesuffix("\r"))
        if parts is None or parts[0] != head:
            return False
        value = " ".join(value.split())
        if head.startswith("|"):
            value = f" {re.sub(r'(?<!\\)\|', lambda _m: chr(92) + '|', value)} "
        elif head == "- [":
            value = "x" if value == "x" else " "
        lines[line_no] = head + value + parts[2] + eol
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes("\n".join(lines).encode("utf-8"))
        os.replace(tmp, path)
        return True


def _inline(text: str) -> str:
    out = []
    for i, part in enumerate(text.split("`")):
        if i % 2:
            out.append(f'<code title="Bấm để sao chép">{html.escape(part)}</code>')
            continue
        s = html.escape(re.sub(r"\\([_|*])", r"\1", part))
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        out.append(re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s))
    return "".join(out)


def _attrs(line_no: int, head: str) -> str:
    return f'data-line="{line_no}" data-head="{html.escape(head)}"'


def _status_control(line_no: int, head: str, value: str) -> str:
    status, note = split_status(value)
    buttons = "".join(
        f'<button type="button" data-v="{s}" aria-pressed="{str(s == status).lower()}">{s}</button>' for s in STATUSES
    )
    note = html.escape(note.replace("\\|", "|"))
    return (f'<div class="rs" {_attrs(line_no, head)}><div class="bt">{buttons}</div>'
            f'<input class="note" value="{note}" placeholder="Ghi chú (nếu có)" aria-label="Ghi chú"></div>')


def _text_control(line_no: int, head: str, value: str) -> str:
    return (f'<textarea class="free" {_attrs(line_no, head)} rows="3" placeholder="Ghi điều xảy ra" '
            f'aria-label="Kết quả">{html.escape(value.replace(chr(92) + "|", "|"))}</textarea>')


def render(md: str) -> str:
    out: list[str] = []
    lines = md.replace("\r\n", "\n").split("\n")
    i, list_tag = 0, ""

    def close_list():
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = ""

    while i < len(lines):
        line = lines[i]
        item = re.match(r"^(-|\d+\.) (.*)$", line)
        if not item:
            close_list()
        if line.startswith("```"):
            end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith("```")), len(lines))
            out.append(f'<pre><code title="Bấm để sao chép">{html.escape(chr(10).join(lines[i + 1:end]))}</code></pre>')
            i = end + 1
            continue
        if line.startswith("|"):
            headers = [c.strip() for c in _CELL_SPLIT.split(line)[1:-1]]
            choose = headers[-1] == "Kết quả"
            out.append("<table><thead><tr>" + "".join(f"<th>{_inline(h)}</th>" for h in headers) + "</tr></thead><tbody>")
            i += 2
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in _CELL_SPLIT.split(lines[i])[1:-1]]
                head, value, _tail = split_line(lines[i])
                control = (_status_control if choose else _text_control)(i, head, value)
                out.append("<tr>" + "".join(
                    f'<td data-h="{html.escape(h)}">{_inline(c)}</td>' for h, c in zip(headers, cells[:-1])
                ) + f"<td>{control}</td></tr>")
                i += 1
            out.append("</tbody></table>")
            continue
        parts = split_line(line)
        if m := re.match(r"^(#+) (.*)$", line):
            n = min(len(m.group(1)), 6)
            out.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
        elif item:
            tag = "ul" if item.group(1) == "-" else "ol"
            if list_tag != tag:
                close_list()
                out.append(f"<{tag}>")
                list_tag = tag
            if parts and parts[0] == "- [":
                checked = " checked" if parts[1] == "x" else ""
                out.append(f'<li class="ck"><label><input type="checkbox" {_attrs(i, parts[0])}{checked}> '
                           f"{_inline(parts[2][2:])}</label></li>")
            else:
                out.append(f"<li>{_inline(item.group(2))}</li>")
        elif parts:
            out.append(f"<p>{_inline(parts[0])}</p>{_status_control(i, parts[0], parts[1])}")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
        i += 1
    close_list()
    return "\n".join(out)


PAGE = """<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kiểm thử OGK</title><style>
:root{color-scheme:light dark;--bg:light-dark(#fff,#14181d);--fg:light-dark(#1d2530,#e3e7ec);--mut:light-dark(#5a6573,#9aa5b1);
--line:light-dark(#d9dee4,#343c46);--soft:light-dark(#f3f5f7,#1f252c);--ok:light-dark(#18794e,#2f9e6b);--bad:light-dark(#c62a2f,#d9474c)}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,"Segoe UI",sans-serif}
main{max-width:1200px;margin:auto;padding:0 16px 64px}
#bar{position:sticky;top:0;z-index:1;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;flex-wrap:wrap;gap:6px 20px;align-items:center}
#msg{color:var(--mut)}#msg.err{color:var(--bad);font-weight:600}
table{width:100%;border-collapse:collapse;margin:12px 0}th,td{border-bottom:1px solid var(--line);padding:10px 8px;text-align:left;vertical-align:top}
th{color:var(--mut);font-size:14px}td:first-child{font-weight:600}td:last-child{width:290px}
code{background:var(--soft);padding:1px 5px;border-radius:4px;cursor:copy;overflow-wrap:anywhere;font-size:.9em}pre code{display:block;padding:12px;white-space:pre-wrap}
.bt{display:flex;gap:6px}button{flex:1;font:inherit;font-size:14px;padding:8px 6px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);cursor:pointer;white-space:nowrap}
button[aria-pressed=true]{background:var(--soft);font-weight:600;border-color:var(--mut)}
button[data-v="Đạt"][aria-pressed=true]{background:var(--ok);border-color:var(--ok);color:#fff}
button[data-v="Không đạt"][aria-pressed=true]{background:var(--bad);border-color:var(--bad);color:#fff}
.note,.free{width:100%;margin-top:6px;font:inherit;font-size:14px;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg)}
p+.rs{max-width:290px}.ck{list-style:none;margin-left:-24px}.todo tr.done{display:none}
@media(max-width:760px){thead{display:none}tr,td,td:last-child{display:block;width:auto}td{border:0;padding:4px 0}tr{border-bottom:1px solid var(--line);padding:12px 0}
.todo tr.done{display:none}td[data-h]:nth-child(n+3)::before{content:attr(data-h) ": ";color:var(--mut)}}
</style></head><body><div id="bar"><b id="count"></b><label><input type="checkbox" id="todo"> Chỉ hiện ca chưa thử</label><span id="msg" role="status"></span></div>
<main id="main">__BODY__</main><script>
const $=(s,r=document)=>[...r.querySelectorAll(s)],msg=document.getElementById('msg');
const picked=r=>r.querySelector('[aria-pressed=true]').dataset.v;
function say(t,e){msg.textContent=t;msg.className=e?'err':''}
function tally(){const r=$('td .rs').map(x=>{const v=picked(x);x.closest('tr').classList.toggle('done',v!=='Chưa thử');return v});
const n=v=>r.filter(x=>x===v).length;document.getElementById('count').textContent=`Đạt ${n('Đạt')} · Không đạt ${n('Không đạt')} · Chưa thử ${n('Chưa thử')}`}
let queue=Promise.resolve();
function save(el,value){say('Đang lưu…');return queue=queue.then(async()=>{try{
const r=await fetch('/save',{method:'POST',headers:{'Content-Type':'application/json','X-Kiem-Thu':'1'},body:JSON.stringify({line:+el.dataset.line,head:el.dataset.head,value})});
if(r.status===409)say('Chưa lưu: tệp .md vừa được sửa ở nơi khác. Hãy tải lại trang rồi chọn lại.',1);
else if(!r.ok)throw 0;else say('Đã lưu lúc '+new Date().toLocaleTimeString('vi'))}
catch{say('Chưa lưu được: kiểm tra cửa sổ kiem_thu.py còn chạy không.',1)}})}
function saveStatus(r){const n=r.querySelector('.note').value.trim();save(r,picked(r)+(n?' — '+n:''))}
document.addEventListener('click',e=>{const b=e.target.closest('.bt button');
if(b){$('button',b.parentNode).forEach(x=>x.setAttribute('aria-pressed',x===b));tally();saveStatus(b.closest('.rs'));return}
const c=e.target.closest('code');if(c&&navigator.clipboard)navigator.clipboard.writeText(c.textContent).then(()=>say('Đã sao chép'))});
document.addEventListener('change',e=>{const t=e.target;if(t.id==='todo')document.getElementById('main').classList.toggle('todo',t.checked);
else if(t.matches('.note'))saveStatus(t.closest('.rs'));else if(t.matches('.free'))save(t,t.value);else if(t.dataset.line)save(t,t.checked?'x':' ')});
tally()</script></body></html>"""


def make_server(path: Path, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def _send(self, code: int, body: str = ""):
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _local(self) -> bool:
            # Chỉ nhận yêu cầu tới đúng địa chỉ cục bộ, để trang web khác không đọc hay sửa được tệp
            return self.headers.get("Host", "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")

        def do_GET(self):
            if not self._local() or self.path != "/":
                return self._send(404)
            self._send(200, PAGE.replace("__BODY__", render(path.read_text(encoding="utf-8"))))

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if not self._local() or self.path != "/save" or self.headers.get("X-Kiem-Thu") != "1":
                return self._send(403)
            try:
                d = json.loads(body)
                line, head, value = int(d["line"]), str(d["head"]), str(d["value"])
            except (ValueError, KeyError, TypeError):
                return self._send(400)
            self._send(200 if save_result(path, line, head, value) else 409)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    p = argparse.ArgumentParser(description="Trang bấm nút ghi kết quả kiểm thử")
    p.add_argument("--file", type=Path, default=DEFAULT_MD)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()
    if not args.file.is_file():
        sys.exit(f"Không tìm thấy tệp kịch bản: {args.file}")
    try:
        srv = make_server(args.file, args.port)
    except OSError:
        srv = make_server(args.file, 0)   # cổng đang bận thì lấy cổng trống bất kỳ
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Mở {url}\nKết quả lưu vào: {args.file}\nCtrl+C để dừng.", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
