from PyQt6.QtWidgets import QApplication, QMenu, QWidget
from PyQt6.QtGui import QColor, QFont, QImage, QImageReader, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, QTimer, Qt, pyqtSignal
from .i18n import T


class PetMenu(QMenu):
    """Меню по ПКМ (обычное меню Qt; оформление задаётся в _style_blueprint_menu)."""


# ----------------------------------------------------------------------------
# Буфер картинок: перетащили картинку на питомца -> она лежит в буфере (до очистки или перезапуска)
# ----------------------------------------------------------------------------
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".jfif", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".ico")
try:                                  # 3D-модели в буфере: загрузчики и рендер лежат в model3d.py рядом с main.py
    import model3d
    MODEL3D_ERR = ""
except Exception as _e3d:  # noqa: BLE001
    model3d = None
    MODEL3D_ERR = ("для 3D нужна библиотека numpy: pip install numpy" if "numpy" in str(_e3d)
                   else "рядом с main.py нет файла model3d.py")
MODEL_EXTS = model3d.MODEL_EXTS if model3d is not None else (".glb", ".gltf", ".obj", ".fbx", ".stl", ".ply", ".off")
BUFFER_MAX_SIDE = 2400          # большие картинки в буфере уменьшаются до этой длинной стороны (экономия памяти)
BUFFER_SNAP = 14                # «зазор» магнита окна буфера, px: ближе этого — окно само прилипает
BUFFER_MAX_DOWNLOAD = 25 * 1024 * 1024


def load_buffer_image(path):
    """Читает картинку с диска (с учётом поворота из EXIF); None, если не получилось."""
    try:
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        sz = reader.size()
        if sz.isValid() and max(sz.width(), sz.height()) > BUFFER_MAX_SIDE:
            k = BUFFER_MAX_SIDE / float(max(sz.width(), sz.height()))
            reader.setScaledSize(QSize(max(1, int(sz.width() * k)), max(1, int(sz.height() * k))))
        img = reader.read()
    except Exception:  # noqa: BLE001
        return None
    if img.isNull():
        return None
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def prepare_buffer_image(img):
    """Картинка из памяти (из браузера и т.п.): ограничиваем размер и приводим к одному формату."""
    if img is None or img.isNull():
        return None
    if max(img.width(), img.height()) > BUFFER_MAX_SIDE:
        img = img.scaled(BUFFER_MAX_SIDE, BUFFER_MAX_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


class BufferItem:
    """Одна картинка в буфере: сама картинка + маленькая превьюшка для сетки."""

    def __init__(self, key, name, image, mesh=None, thumb=None):
        self.key = key              # путь к файлу (или адрес), чтобы не добавлять одно и то же дважды
        self.name = name
        self.image = image
        self.mesh = mesh            # не None — это 3D-модель (image тогда None), thumb — готовая превьюшка
        if mesh is not None:
            self.thumb = thumb
            self.cam = list(model3d.CAM_DEFAULT)      # поворот / масштаб / сдвиг, свои у каждой модели
            return
        t = image
        if max(image.width(), image.height()) > 256:
            t = image.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.thumb = QPixmap.fromImage(t)


class ImageBufferWindow(QWidget):
    """Окошко буфера. Одна картинка — она на всё окно; несколько — сетка превьюшек, как папка.
    ЛКМ по превьюшке — открыть на всё окно, ПКМ в окне — назад к превьюшкам.
    Тянуть окно — за любое место; менять размер — за края и уголки.
    Магнитится к краям экрана и к границам любых окон других программ."""

    MIN_W, MIN_H = 150, 110
    DEF_W, DEF_H = 300, 230
    EDGE = 7                  # ширина «ручки» для изменения размера по краю, px
    TOPBAR = 22
    THUMB = 92                # минимальная сторона превьюшки

    def __init__(self, other_rects):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setMinimumSize(self.MIN_W, self.MIN_H)
        self.resize(self.DEF_W, self.DEF_H)
        self._other_rects = other_rects       # функция: список прямоугольников чужих окон (логические px)
        self.items = []
        self.view = -1                        # -1 — сетка превьюшек, иначе номер открытой картинки
        self.scroll = 0.0
        self.placed = False                   # окно уже ставили на экран (запоминаем положение)
        self._hover = (None, None)
        self._inside = False
        self._press = None
        self._resizing = False
        self._cache = {}
        self._snap_rects = []
        self._font = QFont("Segoe UI", 9)
        self._font.setBold(True)
        self._hq = True                       # 3D: True — гладкая картинка (после остановки), False — быстрая (пока крутишь)
        self._r3d = None                      # кэш последнего кадра 3D: (ключ, QImage)
        self._hq_timer = QTimer(self)
        self._hq_timer.setSingleShot(True)
        self._hq_timer.setInterval(170)
        self._hq_timer.timeout.connect(self._go_hq)

    # ------------------------------------------------------------ 3D
    def _is3d(self):
        return 0 <= self.view < len(self.items) and self.items[self.view].mesh is not None

    def _touch3d(self):
        """Что-то поменялось (крутим, масштаб, размер окна): сначала быстро, через миг — красиво."""
        self._hq = False
        self._hq_timer.start()
        self.update()

    def _go_hq(self):
        self._hq = True
        self.update()

    def _render3d(self, it, w, h):
        dpr = self.devicePixelRatioF()
        key = (id(it), w, h, tuple(it.cam), self._hq, dpr)
        if self._r3d is not None and self._r3d[0] == key:
            return self._r3d[1]
        pw, ph = max(1, int(w * dpr)), max(1, int(h * dpr))
        try:
            arr = model3d.render(it.mesh, tuple(it.cam), pw, ph, ss=2 if self._hq else 1,
                                 max_tris=None if self._hq else 90000)
            img = QImage(arr.tobytes(), arr.shape[1], arr.shape[0], arr.shape[1] * 4,
                         QImage.Format.Format_RGBA8888_Premultiplied).copy()
        except Exception:  # noqa: BLE001
            img = QImage(pw, ph, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(0)
        img.setDevicePixelRatio(dpr)
        self._r3d = (key, img)
        return img

    # ------------------------------------------------------------ содержимое
    def count(self):
        return len(self.items)

    def has_key(self, key):
        return any(it.key == key for it in self.items)

    def add_image(self, key, name, image):
        """True — добавлено; False — такая картинка уже в буфере или она битая."""
        if image is None or image.isNull() or self.has_key(key):
            return False
        self.items.append(BufferItem(key, name, image))
        self._cache.clear()
        self.update()
        return True

    def add_model(self, key, name, mesh, thumb):
        """3D-модель в буфер. True — добавлено; False — такая уже есть."""
        if mesh is None or thumb is None or thumb.isNull() or self.has_key(key):
            return False
        self.items.append(BufferItem(key, name, None, mesh=mesh, thumb=thumb))
        self._cache.clear()
        self.update()
        return True

    def remove(self, idx):
        if 0 <= idx < len(self.items):
            del self.items[idx]
            self._cache.clear()
            if not self.items:
                self.view = -1
                self.hide()
            elif self.view >= len(self.items):
                self.view = -1
            self.update()

    def clear(self):
        self.items = []
        self.view = -1
        self.scroll = 0.0
        self._cache.clear()
        self.hide()

    def reset_view(self):
        """При открытии: одна картинка — сразу на всё окно, несколько — превьюшки."""
        self.view = 0 if len(self.items) == 1 else -1
        self.scroll = 0.0
        self._cache.clear()
        self._r3d = None
        self._hq = True
        self.update()

    # ------------------------------------------------------------ раскладка
    def _cells(self):
        W, H = self.width(), self.height()
        pad, gap = 8, 6
        cols = max(1, int((W - 2 * pad + gap) // (self.THUMB + gap)))
        cell = (W - 2 * pad - (cols - 1) * gap) / float(cols)
        rects = []
        for i in range(len(self.items)):
            r, c = divmod(i, cols)
            rects.append(QRectF(pad + c * (cell + gap), self.TOPBAR + 4 + r * (cell + gap) - self.scroll, cell, cell))
        rows = (len(self.items) + cols - 1) // cols
        content_h = self.TOPBAR + 4 + rows * (cell + gap) + pad - gap
        return rects, max(0.0, content_h - H)

    def _close_rect(self):
        if self.view >= 0:
            return QRectF(self.width() - 28, 6, 20, 20)
        return QRectF(self.width() - 26, 2, 18, 18)

    @staticmethod
    def _del_rect(r):
        return QRectF(r.right() - 19, r.top() + 3, 16, 16)

    def _hit(self, pos):
        if self._close_rect().contains(pos) and (self.view < 0 or self._inside):
            return ("close", None)
        if self.view >= 0:
            if self._is3d() and pos.y() >= self.TOPBAR:
                return ("rot", None)                 # внутри 3D-окна ЛКМ крутит модель; окно тянется за верхнюю полоску
            return ("img", None)
        if pos.y() >= self.TOPBAR:
            cells, _ = self._cells()
            for i, r in enumerate(cells):
                if r.contains(pos):
                    if self._del_rect(r).contains(pos):
                        return ("del", i)
                    return ("cell", i)
        return ("bg", None)

    def _edges(self, pos):
        e = self.EDGE
        return (pos.x() < e, pos.y() < e, pos.x() >= self.width() - e, pos.y() >= self.height() - e)

    @staticmethod
    def _edge_cursor(ed):
        l, t, r, b = ed
        if (l and t) or (r and b):
            return Qt.CursorShape.SizeFDiagCursor
        if (r and t) or (l and b):
            return Qt.CursorShape.SizeBDiagCursor
        if l or r:
            return Qt.CursorShape.SizeHorCursor
        if t or b:
            return Qt.CursorShape.SizeVerCursor
        return None

    # ------------------------------------------------------------ магнит
    def _snap_lines(self, r):
        """Линии, к которым может прилипнуть окно r: края экранов и границы чужих окон
        (только тех, что рядом по другой оси — чтобы не липло к далёким окнам)."""
        S = BUFFER_SNAP
        xs, ys = [], []
        rl, rt, rr, rb = r.x(), r.y(), r.x() + r.width(), r.y() + r.height()
        for (l, t, rg, b) in self._snap_rects:
            if rt < b + S and rb > t - S:
                xs += [l, rg]
            if rl < rg + S and rr > l - S:
                ys += [t, b]
        for scr in QApplication.screens():
            g = scr.availableGeometry()
            if g.adjusted(-S, -S, S, S).intersects(r):
                xs += [g.left(), g.left() + g.width()]
                ys += [g.top(), g.top() + g.height()]
        return xs, ys

    @staticmethod
    def _pull(edges, lines):
        """Насколько надо сдвинуть, чтобы один из краёв встал на ближайшую линию (None — далеко)."""
        best = None
        for e in edges:
            for ln in lines:
                d = ln - e
                if abs(d) <= BUFFER_SNAP and (best is None or abs(d) < abs(best)):
                    best = d
        return best

    def _snap_move(self, raw):
        xs, ys = self._snap_lines(raw)
        dx = self._pull((raw.x(), raw.x() + raw.width()), xs)
        dy = self._pull((raw.y(), raw.y() + raw.height()), ys)
        return QPoint(raw.x() + (dx or 0), raw.y() + (dy or 0))

    def _do_resize(self, gp):
        pr = self._press
        g = pr["start"]
        d = gp - pr["gp"]
        l, t, r, b = g.x(), g.y(), g.x() + g.width(), g.y() + g.height()
        el, et, er, eb = pr["edges"]
        if el:
            l += d.x()
        if er:
            r += d.x()
        if et:
            t += d.y()
        if eb:
            b += d.y()
        norm = QRect(min(l, r), min(t, b), abs(r - l), abs(b - t))
        xs, ys = self._snap_lines(norm)
        if el:
            l += self._pull((l,), xs) or 0
        if er:
            r += self._pull((r,), xs) or 0
        if et:
            t += self._pull((t,), ys) or 0
        if eb:
            b += self._pull((b,), ys) or 0
        mw, mh = self.MIN_W, self.MIN_H
        if r - l < mw:
            if el:
                l = r - mw
            else:
                r = l + mw
        if b - t < mh:
            if et:
                t = b - mh
            else:
                b = t + mh
        self.setGeometry(l, t, r - l, b - t)

    # ------------------------------------------------------------ мышь
    def mousePressEvent(self, event):
        pos = event.position()
        if event.button() == Qt.MouseButton.RightButton:
            if self.view >= 0:                    # ПКМ: свернуть картинку, вернуться к превьюшкам
                self.view = -1
                self.scroll = 0.0
                self._cache.clear()
                self._r3d = None
                self.update()
            return
        if event.button() == Qt.MouseButton.MiddleButton:       # средняя кнопка: сдвинуть 3D-модель
            if self._is3d() and not any(self._edges(pos)) and pos.y() >= self.TOPBAR:
                self._press = {"mode": "rot3d", "gp": event.globalPosition().toPoint(), "pan": True}
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        try:
            self._snap_rects = list(self._other_rects())
        except Exception:  # noqa: BLE001
            self._snap_rects = []
        gp = event.globalPosition().toPoint()
        edges = self._edges(pos)
        if any(edges):
            self._press = {"mode": "resize", "edges": edges, "start": QRect(self.geometry()), "gp": gp}
            self._resizing = True
        else:
            hit = self._hit(pos)
            if hit[0] == "rot":
                pan = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                self._press = {"mode": "rot3d", "gp": gp, "pan": pan}
                self.setCursor(Qt.CursorShape.SizeAllCursor if pan else Qt.CursorShape.ClosedHandCursor)
            else:
                self._press = {"mode": "pending", "gp": gp, "start": self.pos(), "hit": hit, "moved": False}

    def mouseMoveEvent(self, event):
        pos = event.position()
        gp = event.globalPosition().toPoint()
        pr = self._press
        if pr is None:
            ed = self._edges(pos)
            cur = self._edge_cursor(ed) if any(ed) else None
            hit = self._hit(pos)
            if cur is None:
                cur = Qt.CursorShape.OpenHandCursor if hit[0] == "rot" else Qt.CursorShape.ArrowCursor
            self.setCursor(cur)
            if hit != self._hover:
                self._hover = hit
                tip = ""
                if hit[0] == "cell":
                    tip = self.items[hit[1]].name
                elif hit[0] == "del":
                    tip = "✕"
                self.setToolTip(tip)
                self.update()
            return
        if pr["mode"] == "resize":
            self._do_resize(gp)
            return
        if pr["mode"] == "rot3d":
            if self._is3d():
                d = gp - pr["gp"]
                pr["gp"] = gp
                cam = self.items[self.view].cam
                if pr["pan"]:
                    cam[3] = max(-1.5, min(1.5, cam[3] + d.x() / float(max(1, self.width()))))
                    cam[4] = max(-1.5, min(1.5, cam[4] + d.y() / float(max(1, self.height()))))
                else:
                    cam[0] += d.x() * 0.012
                    cam[1] = max(-1.5, min(1.5, cam[1] + d.y() * 0.012))
                self._touch3d()
            return
        d = gp - pr["gp"]
        if not pr["moved"] and (abs(d.x()) > 4 or abs(d.y()) > 4):
            pr["moved"] = True
        if pr["moved"]:
            raw = QRect(pr["start"] + d, self.size())
            self.move(self._snap_move(raw))

    def mouseReleaseEvent(self, event):
        pr = self._press
        self._press = None
        if pr is not None and pr["mode"] == "rot3d":
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if pr is None or event.button() != Qt.MouseButton.LeftButton:
            return
        if pr["mode"] == "resize":
            self._resizing = False
            self._cache.clear()
            if self._is3d():
                self._touch3d()
            self.update()
            return
        if pr["moved"]:
            return
        kind, idx = pr["hit"]
        if kind == "close":
            self.hide()
        elif kind == "del":
            self.remove(idx)
        elif kind == "cell":
            self.view = idx
            self._cache.clear()
            self.update()

    def wheelEvent(self, event):
        if self.view < 0:
            _, mx = self._cells()
            self.scroll = max(0.0, min(mx, self.scroll - event.angleDelta().y() / 120.0 * 40.0))
            self.update()
        elif self._is3d():                                   # колесо: приблизить / отдалить модель
            cam = self.items[self.view].cam
            cam[2] = max(0.15, min(40.0, cam[2] * (1.15 ** (event.angleDelta().y() / 120.0))))
            self._touch3d()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._is3d() and self._hit(event.position())[0] == "rot":
            self.items[self.view].cam = list(model3d.CAM_DEFAULT)      # двойной клик — вернуть вид
            self._touch3d()
            return
        super().mouseDoubleClickEvent(event)

    def enterEvent(self, event):
        self._inside = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._inside = False
        self._hover = (None, None)
        self.update()
        super().leaveEvent(event)

    def resizeEvent(self, event):
        _, mx = self._cells()
        self.scroll = max(0.0, min(mx, self.scroll))
        if self._is3d():
            self._touch3d()
        super().resizeEvent(event)

    # ------------------------------------------------------------ рисование
    def _fitted(self, idx, w, h):
        key = (idx, w, h, self._resizing)
        pm = self._cache.get(key)
        if pm is None:
            dpr = self.devicePixelRatioF()
            mode = Qt.TransformationMode.FastTransformation if self._resizing else Qt.TransformationMode.SmoothTransformation
            s = self.items[idx].image.scaled(max(1, int(w * dpr)), max(1, int(h * dpr)),
                                             Qt.AspectRatioMode.KeepAspectRatio, mode)
            pm = QPixmap.fromImage(s)
            pm.setDevicePixelRatio(dpr)
            if len(self._cache) > 6:
                self._cache.clear()
            self._cache[key] = pm
        return pm

    @staticmethod
    def _draw_x(p, r, hot):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(210, 50, 50, 235) if hot else QColor(0, 0, 0, 150))
        p.drawEllipse(r)
        p.setPen(QPen(QColor(255, 255, 255), 1.6))
        c = r.center()
        k = r.width() * 0.2
        p.drawLine(QPointF(c.x() - k, c.y() - k), QPointF(c.x() + k, c.y() + k))
        p.drawLine(QPointF(c.x() - k, c.y() + k), QPointF(c.x() + k, c.y() - k))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        W, H = self.width(), self.height()
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 8, 8)
        p.fillPath(path, QColor(8, 22, 50, 246))
        p.setClipPath(path)
        hk, hi = self._hover
        if not self.items:
            pass
        elif self.view >= 0:
            inner = QRectF(1, 1, W - 2, H - 2)
            it = self.items[self.view]
            if it.mesh is not None:
                img3 = self._render3d(it, int(inner.width()), int(inner.height()))
                p.drawImage(QPointF(inner.left(), inner.top()), img3)
                if self._inside:
                    # «ручка» сверху (за неё тянется окно) и подсказка снизу
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(255, 255, 255, 70))
                    for dx in (-10, 0, 10):
                        p.drawEllipse(QPointF(W / 2.0 + dx, 9), 1.8, 1.8)
                    f = QFont("Segoe UI", 8)
                    p.setFont(f)
                    p.setPen(QColor(255, 255, 255, 120))
                    p.drawText(QRectF(8, H - 20, W - 16, 16), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                               T("ЛКМ — вращать · колесо — масштаб"))
            else:
                pm = self._fitted(self.view, int(inner.width()), int(inner.height()))
                dpr = pm.devicePixelRatio() or 1.0
                pw, ph = pm.width() / dpr, pm.height() / dpr
                p.drawPixmap(QPointF(inner.left() + (inner.width() - pw) / 2.0, inner.top() + (inner.height() - ph) / 2.0), pm)
            if self._inside:
                self._draw_x(p, self._close_rect(), hk == "close")
        else:
            cells, _ = self._cells()
            p.save()
            p.setClipRect(QRectF(0, self.TOPBAR, W, H - self.TOPBAR))
            p.setClipPath(path, Qt.ClipOperation.IntersectClip)
            for i, r in enumerate(cells):
                if r.bottom() < self.TOPBAR or r.top() > H:
                    continue
                hot = (hk in ("cell", "del") and hi == i)
                p.setPen(QPen(QColor(255, 255, 255, 190 if hot else 70), 1.5 if hot else 1.0))
                p.setBrush(QColor(255, 255, 255, 30 if hot else 18))
                p.drawRoundedRect(r, 5, 5)
                th = self.items[i].thumb
                inner = r.adjusted(3, 3, -3, -3)
                tw, tht = th.width(), th.height()
                k = min(inner.width() / tw, inner.height() / tht)
                dw, dh = tw * k, tht * k
                p.drawPixmap(QRectF(inner.left() + (inner.width() - dw) / 2.0, inner.top() + (inner.height() - dh) / 2.0, dw, dh),
                             th, QRectF(0, 0, tw, tht))
                if self.items[i].mesh is not None:
                    badge = QRectF(r.left() + 5, r.bottom() - 19, 26, 14)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(20, 70, 160, 235))
                    p.drawRoundedRect(badge, 4, 4)
                    p.setPen(QColor(255, 255, 255))
                    p.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
                    p.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), "3D")
                    p.setFont(self._font)
                if hot:
                    self._draw_x(p, self._del_rect(r), hk == "del")
            p.restore()
            # верхняя полоска: счётчик и крестик закрытия окна
            p.setPen(QColor(255, 255, 255, 220))
            p.setFont(self._font)
            p.drawText(QRectF(10, 0, W - 40, self.TOPBAR), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                       "📋 %d" % len(self.items))
            self._draw_x(p, self._close_rect(), hk == "close")
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 200), 1))
        p.drawPath(path)
        p.end()


class _BufferSignal(QObject):
    got = pyqtSignal(str, object)       # адрес, скачанные байты


class _ModelSignal(QObject):
    done = pyqtSignal(str, object, object, str)    # путь, модель, превьюшка (массив), текст ошибки
