"""Biểu tượng khay hệ thống luôn hiển thị khi agent chạy (NT1)."""
import queue
import threading


def draw_icon(locked: bool = False):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill="#b91c1c" if locked else "#0f766e")
    d.ellipse((18, 20, 26, 28), fill="white")
    d.ellipse((38, 20, 46, 28), fill="white")
    d.arc((16, 20, 48, 48), 20, 160, fill="white", width=5)
    return img


class TrayIcon:
    """Bọc pystray. Menu chạy ở luồng khác nên lệnh được đưa vào hàng đợi để luồng Tkinter xử lý."""

    TITLE = "Người Bạn Đồng Hành"

    def __init__(self):
        self.actions: queue.SimpleQueue[str] = queue.SimpleQueue()
        self.visible = False
        self.error = ""
        self._icon = None
        self._locked = False

    def start(self, timeout: float = 5.0) -> bool:
        ready = threading.Event()

        def setup(icon):
            try:
                icon.visible = True
                self.visible = True
                icon.notify("Người Bạn Đồng Hành đang chạy. Bấm biểu tượng để xem ứng dụng ghi nhận gì về em.", self.TITLE)
            except NotImplementedError:
                pass   # một số nền Linux không có thông báo nổi; biểu tượng vẫn hiển thị
            except Exception as e:
                self.visible, self.error = False, str(e)
            finally:
                ready.set()

        try:
            import pystray

            item = pystray.MenuItem
            menu = pystray.Menu(
                item("Mở «Máy của em»", lambda: self.actions.put("open"), default=True),
                item("Xin thêm giờ", lambda: self.actions.put("more_time")),
                item("Ứng dụng này ghi nhận gì về em", lambda: self.actions.put("open")),
            )
            self._icon = pystray.Icon("ogk", draw_icon(), self.TITLE, menu)
            self._icon.run_detached(setup)
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            return False
        ready.wait(timeout)
        return self.visible

    def update(self, title: str, locked: bool):
        if not self.visible:
            return
        self._icon.title = title[:127]
        if locked != self._locked:
            self._locked = locked
            self._icon.icon = draw_icon(locked)

    def stop(self):
        if self._icon and self.visible:
            self.visible = False
            self._icon.stop()
