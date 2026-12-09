"""Огненная комета: прилёт стикера режима прозрачности и вспышка на месте."""
import math
import random
import time

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PyQt6.QtWidgets import QWidget

FLIGHT_SEC = 1.15    # сколько летит комета
BURST_SEC = 0.75     # сколько длится вспышка на месте
SIZE = 440           # сторона окна кометы
TAIL = 190           # наибольшая длина хвоста


class Comet(QWidget):
    """Маленькое прозрачное окно, которое летит вместе с головой кометы. Мышь проходит сквозь него."""

    def __init__(self, screen_rect, target):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus
                            | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.resize(SIZE, SIZE)

        # старт в случайной точке периметра экрана (сверху чаще)
        left, top, right, bottom = screen_rect
        side = random.choices(("top", "left", "right", "bottom"), weights=(4, 2, 2, 1))[0]
        if side in ("top", "bottom"):
            self.start = (random.uniform(left, right), top if side == "top" else bottom)
        else:
            self.start = (left if side == "left" else right,
                          random.uniform(top, top + (bottom - top) * 0.7))
        self.bend = random.choice((-1, 1)) * random.uniform(0.12, 0.28)   # изгиб траектории
        self.head = self.start
        self.target = target
        self.born = time.monotonic()
        self.landed_at = None
        self.trail = []     # (x, y) последние положения головы
        self.sparks = []    # [x, y, vx, vy, время рождения, срок жизни, размер]
        self._last = self.born
        self._move_to_head()
        self.show()

    def _move_to_head(self):
        self.move(int(self.head[0] - SIZE / 2), int(self.head[1] - SIZE / 2))

    def _add_spark(self, x, y, vx, vy, now, life, size):
        self.sparks.append([x, y, vx, vy, now, life, size])

    def step(self, now, target):
        """Один кадр. target — текущее место стикера (оно плывёт по кругу)."""
        dt = min(0.1, now - self._last)
        self._last = now
        self.target = target
        if self.landed_at is None:
            t = min(1.0, (now - self.born) / FLIGHT_SEC)
            u = t * t * (1.6 - 0.6 * t)               # разгоняется к концу
            (x0, y0), (x1, y1) = self.start, target
            mx = (x0 + x1) / 2 - (y1 - y0) * self.bend
            my = (y0 + y1) / 2 + (x1 - x0) * self.bend
            v = 1.0 - u
            self.head = (v * v * x0 + 2 * v * u * mx + u * u * x1,
                         v * v * y0 + 2 * v * u * my + u * u * y1)
            self.trail.append(self.head)
            del self.trail[:-14]
            for _ in range(3):
                self._add_spark(self.head[0] + random.uniform(-8, 8), self.head[1] + random.uniform(-8, 8),
                                random.uniform(-50, 50), random.uniform(-30, 70), now,
                                random.uniform(0.25, 0.55), random.uniform(1.5, 4.0))
            if t >= 1.0:
                self.landed_at = now
                for _ in range(46):
                    a, sp = random.uniform(0, math.tau), random.uniform(70, 260)
                    self._add_spark(self.head[0], self.head[1], math.cos(a) * sp, math.sin(a) * sp,
                                    now, random.uniform(0.35, BURST_SEC), random.uniform(1.5, 4.5))
        else:
            self.head = target
            del self.trail[:2]                         # хвост втягивается
        for s in self.sparks:
            s[0] += s[2] * dt
            s[1] += s[3] * dt
            s[3] += 90 * dt
        self.sparks = [s for s in self.sparks if now - s[4] < s[5]]
        self._move_to_head()
        self.update()

    def landed(self):
        return self.landed_at is not None

    def finished(self, now):
        return self.landed_at is not None and now - self.landed_at >= BURST_SEC

    @staticmethod
    def _glow(p, c, radius, inner, outer, alpha):
        g = QRadialGradient(c, radius)
        for pos, rgb, a in ((0.0, inner, 255), (0.45, outer, 170), (1.0, outer, 0)):
            g.setColorAt(pos, QColor(*rgb, int(a * alpha)))
        p.setBrush(g)
        p.drawEllipse(c, radius, radius)

    def paintEvent(self, event):
        now = time.monotonic()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        ox, oy = self.head[0] - SIZE / 2, self.head[1] - SIZE / 2

        def local(x, y):
            return QPointF(x - ox, y - oy)

        # хвост: цепочка огненных пятен от головы назад
        pts, length = [self.head], 0.0
        for q in reversed(self.trail):
            d = math.dist(pts[-1], q)
            if d < 0.5:
                continue
            if length + d > TAIL:
                k = (TAIL - length) / d
                pts.append((pts[-1][0] + (q[0] - pts[-1][0]) * k, pts[-1][1] + (q[1] - pts[-1][1]) * k))
                break
            length += d
            pts.append(q)
        dense = []
        for a, b in zip(pts, pts[1:]):
            n = max(1, int(math.dist(a, b) / 6))
            dense += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
        for i in range(len(dense) - 1, -1, -1):
            f = 1.0 - i / len(dense)          # 1 у головы, 0 на конце хвоста
            self._glow(p, local(*dense[i]), 4 + 16 * f, (255, int(70 + 150 * f), 20),
                       (255, int(30 + 80 * f), 0), 0.12 + 0.45 * f)

        for x, y, _vx, _vy, born, life, size in self.sparks:
            f = max(0.0, 1.0 - (now - born) / life)
            p.setBrush(QColor(255, int(80 + 175 * f), int(40 * f), int(255 * f)))
            p.drawEllipse(local(x, y), size * f + 0.5, size * f + 0.5)

        c = local(*self.head)
        if self.landed_at is None:
            flick = 1.0 + 0.12 * math.sin(now * 40)
            self._glow(p, c, 38 * flick, (255, 190, 60), (255, 70, 0), 0.9)
            self._glow(p, c, 15 * flick, (255, 255, 235), (255, 210, 80), 1.0)
            return
        k = min(1.0, (now - self.landed_at) / BURST_SEC)
        fade = 1.0 - k
        if k < 0.45:                                        # короткая вспышка
            self._glow(p, c, 40 + 150 * k, (255, 250, 220), (255, 130, 20), 1.0 - k / 0.45)
        p.setBrush(Qt.BrushStyle.NoBrush)
        ring = 30 + 120 * (1.0 - fade ** 3)                 # расходящееся огненное кольцо
        p.setPen(QPen(QColor(255, 140, 30, int(220 * fade)), 1 + 6 * fade))
        p.drawEllipse(c, ring, ring)
        # раскалённая рамка вокруг стикера, постепенно остывает
        for i, w in enumerate((14, 8, 3)):
            p.setPen(QPen(QColor(255, 90 + 70 * i, 10 + 40 * i, int((70 + 80 * i) * fade)), w))
            p.drawRoundedRect(QRectF(c.x() - 54, c.y() - 54, 108, 108), 10, 10)


SHATTER_SEC = 0.95   # сколько длится взрыв искр на месте старого стикера
SHATTER_SIZE = 640


class Shatter(QWidget):
    """Старый стикер сгорает во вспышке, из него разлетаются искры. direction — куда летела комета."""

    def __init__(self, picture, side, center, direction):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus
                            | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.resize(SHATTER_SIZE, SHATTER_SIZE)
        self.move(int(center[0] - SHATTER_SIZE / 2), int(center[1] - SHATTER_SIZE / 2))
        self.picture = picture          # снимок старого стикера
        self.born = time.monotonic()
        dx, dy = direction
        norm = math.hypot(dx, dy) or 1.0
        dx, dy = dx / norm, dy / norm

        # искры: (старт x, старт y, скорость x, скорость y, срок жизни, размер)
        self.sparks = []
        half = side * 0.4
        for _ in range(150):
            a, sp = random.uniform(0, math.tau), random.uniform(80, 400)
            self.sparks.append((
                random.uniform(-half, half), random.uniform(-half, half),
                math.cos(a) * sp + dx * 130, math.sin(a) * sp + dy * 130,
                random.uniform(0.35, SHATTER_SEC), random.uniform(1.5, 4.5)))
        self.show()

    def finished(self, now):
        return now - self.born >= SHATTER_SEC

    def paintEvent(self, event):
        t = time.monotonic() - self.born
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        c = QPointF(SHATTER_SIZE / 2, SHATTER_SIZE / 2)

        # старый стикер быстро сгорает
        if t < 0.18:
            dpr = self.picture.devicePixelRatio()
            pw, ph = self.picture.width() / dpr, self.picture.height() / dpr
            p.setOpacity(1.0 - t / 0.18)
            p.drawPixmap(QPointF(c.x() - pw / 2, c.y() - ph / 2), self.picture)
            p.setOpacity(1.0)

        # вспышка и кольцо
        k = min(1.0, t / SHATTER_SEC)
        p.setPen(Qt.PenStyle.NoPen)
        if k < 0.4:
            Comet._glow(p, c, 50 + 170 * k, (255, 250, 220), (255, 130, 20), 1.0 - k / 0.4)
        fade = 1.0 - k
        p.setBrush(Qt.BrushStyle.NoBrush)
        ring = 30 + 170 * (1.0 - fade ** 3)
        p.setPen(QPen(QColor(255, 140, 30, int(200 * fade)), 1 + 5 * fade))
        p.drawEllipse(c, ring, ring)

        # искры с огненными хвостиками
        slow = (1.0 - math.exp(-2.5 * t)) / 2.5              # воздух тормозит разлёт
        for sx, sy, vx, vy, life, size in self.sparks:
            f = 1.0 - t / life
            if f <= 0:
                continue
            x = c.x() + sx + vx * slow
            y = c.y() + sy + vy * slow + 120 * t * t
            col = QColor(255, int(80 + 175 * f), int(40 * f), int(255 * f))
            pen = QPen(col, max(1.0, size * f))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(x, y), QPointF(x - vx * 0.035, y - vy * 0.035))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(x, y), size * f + 0.5, size * f + 0.5)
