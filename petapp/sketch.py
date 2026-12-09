import json
import math
import os
import random
import time
import urllib.request
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtCore import QObject, QPointF, QRect, QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import QWidget
from .i18n import T
from .sprites import _pose_log


def make_sticker_webp(img, path, pad=8):
    """Стикер в формате Telegram: .webp с прозрачностью, длинная сторона 512 px. True, если сохранилось."""
    try:
        from PyQt6.QtGui import QImageWriter
        qt_webp = b"webp" in [bytes(f).lower() for f in QImageWriter.supportedImageFormats()]
        k = (512 - 2 * pad) / float(max(img.width(), img.height(), 1))
        sw, sh = max(1, int(round(img.width() * k))), max(1, int(round(img.height() * k)))
        scaled = img.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        out = QImage(sw + 2 * pad, sh + 2 * pad, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(pad, pad, scaled)
        p.end()
        if qt_webp and out.save(path, "WEBP", 100) and os.path.isfile(path):
            return True
        try:                                  # у Qt нет WebP — пробуем Pillow (pip install pillow)
            from PIL import Image
            o = out.convertToFormat(QImage.Format.Format_RGBA8888)
            ptr = o.constBits()
            ptr.setsize(o.sizeInBytes())
            im = Image.frombuffer("RGBA", (o.width(), o.height()), bytes(ptr), "raw", "RGBA", o.bytesPerLine(), 1)
            im.save(path, "WEBP", lossless=True, exact=True)
            return os.path.isfile(path)
        except Exception as e:  # noqa: BLE001
            _pose_log("стикер: не удалось сохранить WebP: " + repr(e))
            return False
    except Exception as e:  # noqa: BLE001
        _pose_log("стикер: ошибка WebP: " + repr(e))
        return False


class NoteTitle(QWidget):
    """Надпись «Заметка» над дощечкой для рисования: киберпанк, фиолетовые переливы, глитч.
    Без фона и не мешает мыши."""
    W, H = 210, 46
    SLICES = 6
    PALETTE = (QColor(120, 40, 255), QColor(190, 60, 255), QColor(255, 60, 220),
               QColor(110, 90, 255), QColor(0, 220, 255), QColor(150, 50, 255))

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.resize(self.W, self.H)
        self.font_t = QFont("Segoe UI", 19)
        self.font_t.setWeight(QFont.Weight.Black)
        self._t0 = time.monotonic()
        self._glitch_until = 0.0
        self._next_glitch = self._t0 + 1.0
        self._shifts = [0.0] * self.SLICES
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event):
        self._t0 = time.monotonic()
        self._next_glitch = self._t0 + 0.6
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self):
        now = time.monotonic()
        if now >= self._next_glitch and now >= self._glitch_until:
            self._glitch_until = now + random.uniform(0.10, 0.24)
            self._next_glitch = self._glitch_until + random.uniform(0.9, 2.6)
            self._shifts = [random.uniform(-7.0, 7.0) if random.random() < 0.6 else 0.0
                            for _ in range(self.SLICES)]
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.monotonic()
        ph = now - self._t0
        glitching = now < self._glitch_until
        text = T("Заметка").upper()
        fm = QFontMetricsF(self.font_t)
        sp = 3.0
        total = sum(fm.horizontalAdvance(ch) for ch in text) + sp * max(0, len(text) - 1)
        x0 = (self.W - total) / 2.0
        base = (self.H - 8 - (fm.ascent() + fm.descent())) / 2.0 + fm.ascent()
        path = QPainterPath()
        x = x0
        for ch in text:
            path.addText(x, base, self.font_t, ch)
            x += fm.horizontalAdvance(ch) + sp
        # переливающийся градиент: сдвигается вправо и зациклен
        shift = (ph * 0.35) % 1.0
        g = QLinearGradient(QPointF(x0 + shift * total, 0), QPointF(x0 + shift * total + total, 0))
        g.setSpread(QLinearGradient.Spread.RepeatSpread)
        n = len(self.PALETTE)
        for i, col in enumerate(self.PALETTE):
            g.setColorAt(i / float(n), col)
        g.setColorAt(1.0, self.PALETTE[0])
        # неоновое свечение вокруг букв (пульсирует)
        k = 0.75 + 0.25 * math.sin(ph * 3.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for w, a in ((9.0, 26), (6.0, 44), (3.5, 74)):
            pen = QPen(QColor(170, 70, 255, int(a * k)), w)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPath(path)
        # сами буквы — полосками по высоте, чтобы при глитче полоски «съезжали»
        sh = self.H / float(self.SLICES)
        for i in range(self.SLICES):
            p.save()
            p.setClipRect(QRectF(0, i * sh, self.W, sh))
            dx = self._shifts[i] if glitching else 0.0
            p.translate(dx, 0)
            if glitching and dx != 0.0:               # RGB-расслоение
                p.setPen(Qt.PenStyle.NoPen)
                p.save()
                p.translate(-3, 0)
                p.setBrush(QColor(0, 255, 240, 150))
                p.drawPath(path)
                p.restore()
                p.save()
                p.translate(3, 0)
                p.setBrush(QColor(255, 0, 110, 150))
                p.drawPath(path)
                p.restore()
            p.setPen(QPen(QColor(236, 218, 255, 200), 0.8))
            p.setBrush(QBrush(g))
            p.drawPath(path)
            p.restore()
        # тонкая неоновая линия под надписью
        ly = self.H - 6.0
        p.setPen(QPen(QColor(170, 70, 255, int(60 * k)), 6.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x0, ly), QPointF(x0 + total, ly))
        p.setPen(QPen(QBrush(g), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x0, ly), QPointF(x0 + total, ly))
        p.end()


class _TgSignal(QObject):
    done = pyqtSignal(bool, str)


def _tg_call(token, method, fields=None, files=None, timeout=25.0):
    """Один вызов Telegram Bot API (multipart). Возвращает разобранный JSON-ответ."""
    boundary = "----pet" + os.urandom(8).hex()
    body = b""
    for k, v in (fields or {}).items():
        body += ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, k, v)).encode("utf-8")
    for k, (fn, data, ctype) in (files or {}).items():
        body += ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: %s\r\n\r\n'
                 % (boundary, k, fn, ctype)).encode("utf-8") + data + b"\r\n"
    body += ("--%s--\r\n" % boundary).encode("utf-8")
    req = urllib.request.Request("https://api.telegram.org/bot%s/%s" % (token, method), data=body,
                                 headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            return {"ok": False, "description": str(e)}


def tg_add_sticker(token, user_id, set_name, webp_path, emoji="✏️"):
    """Добавляет .webp в личный набор стикеров (создаёт набор, если его ещё нет) и ставит
    новый стикер первым. Возвращает (успех, сообщение)."""
    try:
        me = _tg_call(token, "getMe")
        if not me.get("ok"):
            return False, "токен не подошёл: " + str(me.get("description", ""))
        full = "%s_by_%s" % (set_name, me["result"]["username"])
        with open(webp_path, "rb") as f:
            data = f.read()
        files = {"f": (os.path.basename(webp_path), data, "image/webp")}
        item = {"sticker": "attach://f", "format": "static", "emoji_list": [emoji]}
        exists = _tg_call(token, "getStickerSet", {"name": full}).get("ok")
        if exists:
            r = _tg_call(token, "addStickerToSet", {"user_id": user_id, "name": full,
                                                     "sticker": json.dumps(item)}, files)
        else:
            r = _tg_call(token, "createNewStickerSet", {"user_id": user_id, "name": full,
                                                         "title": "Pet stickers",
                                                         "stickers": json.dumps([item])}, files)
        if not r.get("ok"):
            return False, str(r.get("description", "ошибка Telegram"))
        try:                                   # новый стикер — первым в наборе
            st = _tg_call(token, "getStickerSet", {"name": full})
            fid = st["result"]["stickers"][-1]["file_id"]
            _tg_call(token, "setStickerPositionInSet", {"sticker": fid, "position": 0})
        except Exception:  # noqa: BLE001
            pass
        return True, full
    except Exception as e:  # noqa: BLE001
        return False, repr(e)


class SketchPanel(QWidget):
    """Белая дощечка над головой питомца: рисуем кистью-точкой, курсор — карандашик.
    Под дощечкой: слева кнопка толщины (открывает ползунок), по центру «Ок», справа цветной
    кружок (открывает палитру). Рисунок хранится на прозрачном слое (в 2 раза подробнее
    экрана), поэтому после «Ок» получается PNG без фона."""
    ok_clicked = pyqtSignal()
    style_changed = pyqtSignal()       # поменяли цвет или толщину

    CW, CH = 300, 180          # область рисования
    PAD = 10
    BTN_W, BTN_H = 84, 28
    SIDE_W = 38                # кнопка толщины
    DOT_D = 26                 # цветной кружок
    TAIL = 9
    SCALE = 2                  # во сколько раз слой подробнее экрана
    W_MIN, W_MAX = 1.0, 14.0
    SW, SG = 22, 6             # размер квадратика палитры и промежуток
    COLORS = ("#000000", "#555555", "#ffffff", "#e53935", "#fb8c00", "#fdd835",
              "#43a047", "#00acc1", "#1e53e5", "#8e24aa", "#ec407a", "#795548")
    BG_COLORS = ("#ffffff", "#fff8c4", "#f1f1f1", "#cfe8ff", "#d5f5d5", "#ffd9e0",
                 "#ffe0b2", "#e1d5f5", "#000000", "#333333", "#1e3a5f", "#2e5d3a")

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus   # клавиатура остаётся у питомца
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.pen_w = 2.6
        self.pen_color = QColor(0, 0, 0)
        self.bg_color = QColor(255, 255, 255)   # цвет фона дощечки
        self.png_mode = False                   # True: без фона (прозрачный PNG), False: с фоном
        self.body_h = self.PAD + self.CH + 8 + self.BTN_H + self.PAD
        self.resize(self.CW + self.PAD * 2 + 4, self.body_h + self.TAIL + 4)
        self.font_b = QFont("Segoe UI", 10)
        self.font_b.setBold(True)
        self.font_s = QFont("Segoe UI", 8)
        self._pencil = self._make_pencil()
        self._btn_hover = False
        self._popup = None         # None / "color" / "width"
        self._sl_drag = False
        self._last = None
        self._bbox = None
        self.layer = None
        self.clear()

    # ---- карандашик вместо курсора (кончик — «горячая точка» курсора)
    @staticmethod
    def _make_pencil():
        pm = QPixmap(32, 32)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(3.0, 29.0)
        p.rotate(-45.0)                    # локальная ось X смотрит вверх-вправо
        p.setPen(QPen(QColor(60, 50, 40), 1.0))
        p.setBrush(QColor(60, 60, 60))     # грифель
        p.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(6, -2.6), QPointF(6, 2.6)]))
        p.setBrush(QColor(238, 206, 160))  # дерево
        p.drawPolygon(QPolygonF([QPointF(6, -2.6), QPointF(11, -3.5), QPointF(11, 3.5), QPointF(6, 2.6)]))
        p.setBrush(QColor(250, 205, 40))   # корпус
        p.drawRect(QRectF(11, -3.5, 17, 7))
        p.setBrush(QColor(170, 175, 185))  # металлический ободок
        p.drawRect(QRectF(28, -3.5, 3, 7))
        p.setBrush(QColor(240, 130, 150))  # ластик
        p.drawRect(QRectF(31, -3.5, 4, 7))
        p.end()
        return QCursor(pm, 3, 29)

    # ---- слой с рисунком
    def clear(self):
        s = self.SCALE
        self.layer = QImage(self.CW * s, self.CH * s, QImage.Format.Format_ARGB32_Premultiplied)
        self.layer.fill(Qt.GlobalColor.transparent)
        self._last = None
        self._bbox = None
        self._popup = None
        self._sl_drag = False
        self._undo = []            # снимки слоя перед каждым штрихом (для отмены ПКМ)
        self.update()

    def undo(self):
        """Отменить последний штрих (одно движение с зажатой левой кнопкой)."""
        if self._last is not None or not self._undo:
            return
        self.layer, self._bbox = self._undo.pop()
        self.update()

    def is_empty(self):
        return self._bbox is None

    def result_image(self):
        """Готовая картинка (QImage ARGB32) или None, если ничего не нарисовано.
        «PNG» включена — рисунок обрезан по краям и лежит на прозрачном фоне;
        выключена — вся дощечка целиком, залитая цветом фона."""
        if self._bbox is None:
            return None
        if not self.png_mode:
            out = QImage(self.layer.width(), self.layer.height(), QImage.Format.Format_ARGB32_Premultiplied)
            out.fill(self.bg_color)
            p = QPainter(out)
            p.drawImage(0, 0, self.layer)
            p.end()
            return out.convertToFormat(QImage.Format.Format_ARGB32)
        x0, y0, x1, y1 = self._bbox
        pad = 6
        r = QRect(int(x0) - pad, int(y0) - pad, int(x1 - x0) + 2 * pad, int(y1 - y0) + 2 * pad)
        r = r.intersected(QRect(0, 0, self.layer.width(), self.layer.height()))
        if r.isEmpty():
            return None
        return self.layer.copy(r).convertToFormat(QImage.Format.Format_ARGB32)

    # ---- геометрия
    def _canvas(self):
        return QRectF(2 + self.PAD, 2 + self.PAD, self.CW, self.CH)

    def _row_y(self):
        return self._canvas().bottom() + 8

    def _btn(self):
        return QRectF(2 + (self.width() - 4 - self.BTN_W) / 2.0, self._row_y(), self.BTN_W, self.BTN_H)

    def _width_btn(self):
        return QRectF(self._canvas().left(), self._row_y(), self.SIDE_W, self.BTN_H)

    def _color_btn(self):
        c = self._canvas()
        d = self.DOT_D
        return QRectF(c.right() - d, self._row_y() + (self.BTN_H - d) / 2.0, d, d)

    def _bg_btn(self):
        cb = self._color_btn()
        return QRectF(cb.left() - 8 - cb.width(), cb.top(), cb.width(), cb.height())

    def _png_btn(self):
        return QRectF(self._width_btn().right() + 10, self._row_y(), 54, self.BTN_H)

    def _palette(self):
        return self.BG_COLORS if self._popup == "bg" else self.COLORS

    @staticmethod
    def _contrast(qc):
        """Чёрный или белый — что лучше видно на цвете qc."""
        lum = 0.299 * qc.red() + 0.587 * qc.green() + 0.114 * qc.blue()
        return QColor(0, 0, 0) if lum > 140 else QColor(255, 255, 255)

    def _popup_rect(self):
        c = self._canvas()
        if self._popup in ("color", "bg"):
            w = self.SW * 6 + self.SG * 7
            h = self.SW * 2 + self.SG * 3
            return QRectF(c.right() - w - 6, c.bottom() - h - 6, w, h)
        if self._popup == "width":
            return QRectF(c.left() + 6, c.bottom() - 44 - 6, 190, 44)
        return None

    def _swatch(self, i):
        r = self._popup_rect()
        col, row = i % 6, i // 6
        return QRectF(r.left() + self.SG + col * (self.SW + self.SG),
                      r.top() + self.SG + row * (self.SW + self.SG), self.SW, self.SW)

    def _track(self):
        r = self._popup_rect()
        return r.left() + 16, r.right() - 48, r.center().y()

    def _set_width_from_x(self, x):
        x0, x1, _ = self._track()
        t = max(0.0, min(1.0, (x - x0) / max(1.0, x1 - x0)))
        v = self.W_MIN + t * (self.W_MAX - self.W_MIN)
        self.pen_w = round(v * 2.0) / 2.0
        self.update()

    # ---- рисование
    def _dot(self, a, b=None):
        """Линия (или точка) на прозрачном слое; a, b — в координатах области рисования."""
        s = float(self.SCALE)
        p = QPainter(self.layer)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self.pen_color, self.pen_w * s)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        pa = QPointF(a.x() * s, a.y() * s)
        pb = QPointF(b.x() * s, b.y() * s) if b is not None else pa
        if b is None:
            p.drawPoint(pa)
        else:
            p.drawLine(pa, pb)
        p.end()
        r = self.pen_w * s / 2.0 + 1.0
        xs = (pa.x(), pb.x())
        ys = (pa.y(), pb.y())
        x0, x1, y0, y1 = min(xs) - r, max(xs) + r, min(ys) - r, max(ys) + r
        if self._bbox is None:
            self._bbox = (x0, y0, x1, y1)
        else:
            bx0, by0, bx1, by1 = self._bbox
            self._bbox = (min(bx0, x0), min(by0, y0), max(bx1, x1), max(by1, y1))
        self.update()

    def _to_canvas(self, pos):
        c = self._canvas()
        x = max(0.0, min(float(self.CW), pos.x() - c.left()))
        y = max(0.0, min(float(self.CH), pos.y() - c.top()))
        return QPointF(x, y)

    # ---- отрисовка
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w_ = self.width()
        body = QRectF(2, 2, w_ - 4, self.body_h)
        path = QPainterPath()
        path.addRoundedRect(body, 12, 12)
        tail = QPainterPath()
        cx = w_ / 2.0
        tail.moveTo(cx - 8, body.bottom() - 1)
        tail.lineTo(cx, body.bottom() + self.TAIL)
        tail.lineTo(cx + 8, body.bottom() - 1)
        tail.closeSubpath()
        path = path.united(tail)
        p.setPen(QPen(QColor(90, 90, 90), 2))
        p.setBrush(QColor(255, 255, 255, 250))
        p.drawPath(path)
        # белая «доска» с тонкой рамкой и рисунок на ней
        c = self._canvas()
        p.setPen(QPen(QColor(215, 215, 222), 1))
        p.setBrush(self.bg_color)
        p.drawRoundedRect(c, 6, 6)
        p.drawImage(c, self.layer)
        # кнопка толщины (слева): точка нынешнего размера
        wb = self._width_btn()
        p.setPen(QPen(QColor(190, 190, 200), 1))
        p.setBrush(QColor(244, 244, 248) if self._popup != "width" else QColor(225, 232, 245))
        p.drawRoundedRect(wb, 8, 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(30, 30, 30))
        rr = max(1.0, min(self.pen_w, self.W_MAX) / 2.0)
        p.drawEllipse(wb.center(), rr, rr)
        # «Ок» по центру
        b = self._btn()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(30, 150, 70) if self._btn_hover else QColor(40, 160, 80))
        p.drawRoundedRect(b, 8, 8)
        p.setFont(self.font_b)
        p.setPen(QColor(255, 255, 255))
        p.drawText(b, int(Qt.AlignmentFlag.AlignCenter), T("Ок"))
        # цветной кружок (справа)
        cb = self._color_btn()
        p.setPen(QPen(QColor(120, 120, 130), 2))
        p.setBrush(self.pen_color)
        p.drawEllipse(cb.adjusted(1, 1, -1, -1))
        ctr = cb.center()                          # маленький штрих внутри: это цвет кисти
        p.setPen(QPen(self._contrast(self.pen_color), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(ctr.x() - 4.5, ctr.y() + 4.5), QPointF(ctr.x() + 4.5, ctr.y() - 4.5))
        # кружок цвета фона (слева от цвета кисти)
        bb = self._bg_btn()
        p.setPen(QPen(QColor(120, 120, 130), 2))
        p.setBrush(self.bg_color)
        p.drawEllipse(bb.adjusted(1, 1, -1, -1))
        bc = bb.center()                           # маленькая «дощечка» внутри: это цвет фона
        p.setPen(QPen(self._contrast(self.bg_color), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(bc.x() - 5, bc.y() - 4, 10, 8), 1.5, 1.5)
        # галочка «PNG»
        pb = self._png_btn()
        box = QRectF(pb.left(), pb.center().y() - 7, 14, 14)
        p.setPen(QPen(QColor(120, 120, 130), 1.5))
        p.setBrush(QColor(40, 110, 225) if self.png_mode else QColor(255, 255, 255))
        p.drawRoundedRect(box, 3, 3)
        if self.png_mode:
            p.setPen(QPen(QColor(255, 255, 255), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline(QPolygonF([QPointF(box.left() + 3, box.center().y() + 0.5),
                                      QPointF(box.left() + 6, box.bottom() - 4),
                                      QPointF(box.right() - 3, box.top() + 4)]))
        p.setFont(self.font_s)
        p.setPen(QColor(60, 60, 70))
        p.drawText(QRectF(box.right() + 5, pb.top(), 34, pb.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "PNG")
        # всплывающая палитра / ползунок — поверх доски
        pr = self._popup_rect()
        if pr is not None:
            p.setPen(QPen(QColor(150, 150, 160), 1))
            p.setBrush(QColor(250, 250, 253))
            p.drawRoundedRect(pr, 8, 8)
            if self._popup in ("color", "bg"):
                cur = self.bg_color if self._popup == "bg" else self.pen_color
                for i, col in enumerate(self._palette()):
                    sr = self._swatch(i)
                    qc = QColor(col)
                    sel = qc == cur
                    p.setPen(QPen(QColor(30, 110, 230) if sel else QColor(170, 170, 180), 2 if sel else 1))
                    p.setBrush(qc)
                    p.drawRoundedRect(sr, 5, 5)
            else:
                x0, x1, cy = self._track()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(205, 208, 218))
                p.drawRoundedRect(QRectF(x0, cy - 2, x1 - x0, 4), 2, 2)
                t = (self.pen_w - self.W_MIN) / (self.W_MAX - self.W_MIN)
                hx = x0 + max(0.0, min(1.0, t)) * (x1 - x0)
                p.setBrush(QColor(40, 110, 225))
                p.drawEllipse(QPointF(hx, cy), 8, 8)
                p.setBrush(self.pen_color)
                rr = max(1.0, self.pen_w / 2.0)
                p.drawEllipse(QPointF(pr.right() - 24, cy), rr, rr)
        p.end()

    # ---- мышь
    def _update_cursor(self, pos):
        pr = self._popup_rect()
        if pr is not None and pr.contains(pos):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif (self._btn().contains(pos) or self._width_btn().contains(pos)
              or self._color_btn().contains(pos) or self._bg_btn().contains(pos)
              or self._png_btn().contains(pos)):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif self._canvas().contains(pos) and self._popup is None:
            self.setCursor(self._pencil)
        else:
            self.unsetCursor()

    def _toggle(self, name):
        self._popup = None if self._popup == name else name
        self._sl_drag = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            if self._popup is not None:        # открыто окошко цвета/толщины — ПКМ его закрывает
                self._popup = None
                self._sl_drag = False
                self.update()
            else:
                self.undo()                    # иначе — отмена последнего штриха
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        pr = self._popup_rect()
        if pr is not None and pr.contains(pos):
            if self._popup in ("color", "bg"):
                for i, col in enumerate(self._palette()):
                    if self._swatch(i).contains(pos):
                        if self._popup == "bg":
                            self.bg_color = QColor(col)
                        else:
                            self.pen_color = QColor(col)
                        self._popup = None
                        self.update()
                        self.style_changed.emit()
                        break
            else:
                self._sl_drag = True
                self._set_width_from_x(pos.x())
            return
        if self._width_btn().contains(pos):
            self._toggle("width")
            return
        if self._color_btn().contains(pos):
            self._toggle("color")
            return
        if self._bg_btn().contains(pos):
            self._toggle("bg")
            return
        if self._png_btn().contains(pos):
            self.png_mode = not self.png_mode
            self._popup = None
            self.update()
            self.style_changed.emit()
            return
        if self._popup is not None:        # клик мимо окошка — просто закрыть его
            if self._popup == "width":
                self.style_changed.emit()
            self._popup = None
            self.update()
            return
        if self._btn().contains(pos):
            self.ok_clicked.emit()
            return
        if self._canvas().contains(pos):
            self._undo.append((self.layer.copy(), self._bbox))   # состояние до штриха
            if len(self._undo) > 40:
                del self._undo[0]
            pt = self._to_canvas(pos)
            self._last = pt
            self._dot(pt)              # просто клик — тоже точка

    def mouseMoveEvent(self, event):
        pos = event.position()
        hov = self._btn().contains(pos)
        if hov != self._btn_hover:
            self._btn_hover = hov
            self.update()
        self._update_cursor(pos)
        if self._sl_drag and (event.buttons() & Qt.MouseButton.LeftButton):
            self._set_width_from_x(pos.x())
            return
        if self._last is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            pt = self._to_canvas(pos)
            self._dot(self._last, pt)
            self._last = pt

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._sl_drag:
                self._sl_drag = False
                self.style_changed.emit()
            self._last = None

    def leaveEvent(self, event):
        self._btn_hover = False
        self._last = None
        self.update()
