import collections
import math
import random
import time
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient, QTransform
from PyQt6.QtWidgets import QWidget
from PyQt6.QtCore import QObject, QPointF, QRectF, QTimer, Qt, pyqtSignal
from .comet import Comet, Shatter
from .info_card import InfoCard

MAX_TILT = 10.0     # наибольший наклон стикера к мышке, градусы (как у развёрнутой карточки)
DEPTH = 5           # "толщина" стикера при наклоне, пиксели


_FIRE_SPRITES = []


def _fire_sprites():
    """Мягкие пятна огня от белёсо-жёлтого до тёмно-красного (создаются один раз)."""
    if not _FIRE_SPRITES:
        stops = ((0.0, (255, 245, 190)), (0.25, (255, 200, 60)), (0.5, (255, 120, 10)),
                 (0.75, (210, 45, 0)), (1.0, (110, 15, 0)))
        n = 10
        for i in range(n):
            u = i / (n - 1)
            col = stops[-1][1]
            for (u0, c0), (u1, c1) in zip(stops, stops[1:]):
                if u <= u1:
                    f = (u - u0) / (u1 - u0)
                    col = tuple(int(a + (b - a) * f) for a, b in zip(c0, c1))
                    break
            pm = QPixmap(64, 64)
            pm.fill(Qt.GlobalColor.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            q.setPen(Qt.PenStyle.NoPen)
            g = QRadialGradient(QPointF(32, 32), 32)
            g.setColorAt(0.0, QColor(*col, 255))
            g.setColorAt(0.35, QColor(*col, 150))
            g.setColorAt(1.0, QColor(*col, 0))
            q.setBrush(g)
            q.drawEllipse(QPointF(32, 32), 32, 32)
            q.end()
            _FIRE_SPRITES.append(pm)
    return _FIRE_SPRITES



class InfoSticker(QWidget):
    """Квадратный белый стикер с заголовком. Летает, дышит (меняет размер)."""
    clicked = pyqtSignal(object)
    BASE = 104

    def __init__(self, title, short, detail, url):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.title, self.short, self.detail, self.url = title, short, detail, url
        side = int(self.BASE * 2.6)        # запас вокруг стикера для языков пламени
        self.resize(side, side)
        self.ox = self.oy = 0.0       # смещение от питомца
        self.vx = self.vy = 0.0
        self.heading = random.uniform(0, 2 * math.pi)
        self.phase = random.uniform(0, 2 * math.pi)
        self.pulse = random.uniform(0.8, 1.2)
        self.angle = None
        self.tilt = random.uniform(-4, 4)
        self.born = time.monotonic()
        self.dying_since = None
        self.pinned = False   # ПКМ закрепляет стикер (он горит): летает как раньше, но не уступает место новым
        self.scale = 0.3
        self.alpha = 0.0
        self._font = QFont("Segoe UI", 10)
        self._font.setBold(True)
        self._fit_title()
        # закреплённый стикер горит (см. paintEvent): огонь собран из множества мягких частиц,
        # которые поднимаются от кромки, краснеют и гаснут; у каждой свой ритм
        rnd = random.Random(random.getrandbits(32))
        h = self.BASE / 2
        self._fire = []         # (x0, y0, период, фаза, размер, подъём, наклон наружу, качание, частота качания)
        for _ in range(86):
            r = rnd.random()
            if r < 0.58:        # верхняя кромка — самый высокий огонь, в середине выше
                x0 = rnd.uniform(-h + 4, h - 4)
                y0 = -h + 10
                rise = rnd.uniform(46, 70) * (1.0 - 0.3 * abs(x0) / h)
                lean = x0 * 0.16
            elif r < 0.88:      # бока
                x0 = math.copysign(h - 2, rnd.random() - 0.5)
                y0 = rnd.uniform(-h + 14, h - 10)
                rise = rnd.uniform(34, 54)
                lean = math.copysign(rnd.uniform(6, 16), x0)
            else:               # низ
                x0 = rnd.uniform(-h + 8, h - 8)
                y0 = h - 6
                rise = rnd.uniform(22, 34)
                lean = x0 * 0.25
            self._fire.append((x0, y0, rnd.uniform(0.75, 1.35), rnd.random(), rnd.uniform(11, 19),
                               rise, lean, rnd.uniform(3, 8), rnd.uniform(4, 9)))
        self._sparks = []       # (x0, y0, период, фаза, подъём, качание, частота, размер) — летящие искры
        for _ in range(22):
            if rnd.random() < 0.65:
                x0, y0 = rnd.uniform(-h, h), -h + 8
            else:
                x0, y0 = math.copysign(h, rnd.random() - 0.5), rnd.uniform(-h, h * 0.6)
            self._sparks.append((x0, y0, rnd.uniform(1.1, 2.3), rnd.random(), rnd.uniform(55, 82),
                                 rnd.uniform(4, 12), rnd.uniform(2, 5), rnd.uniform(1.1, 2.4)))
        self._pin_k = 0.0                 # 0 — обычный белый стикер, 1 — горит в полную силу
        self._pin_last = time.monotonic()
        self._tx = self._ty = 0.0         # наклон к мышке, -1..1 (объём, как у развёрнутой карточки)
        self._lift = 0.0                   # 0 — мышки нет рядом, 1 — мышка над стикером

    def _fit_title(self):
        """Подбирает размер шрифта так, чтобы название целиком влезло в стикер, даже если в нём
        длинное слово. Если и самый мелкий шрифт не помогает, слово переносится прямо внутри."""
        aw = self.BASE - 18.0                      # область текста: стикер минус поля по 9 px
        flags = int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap)
        words = self.title.split() or [self.title]
        for size in (10, 9, 8, 7.5, 7, 6.5, 6):
            font = QFont("Segoe UI")
            font.setPointSizeF(size)
            font.setBold(True)
            fm = QFontMetricsF(font)
            if max(fm.horizontalAdvance(w) for w in words) > aw:
                continue                           # самое длинное слово не помещается по ширине
            if fm.boundingRect(QRectF(0, 0, aw, 10000), flags, self.title).height() <= aw:
                self._font, self._title_flags = font, flags
                return
        font = QFont("Segoe UI")
        font.setPointSizeF(6)
        font.setBold(True)
        self._font = font
        self._title_flags = flags | int(Qt.TextFlag.TextWrapAnywhere)   # крайний случай: рвём слово

    def square(self):
        s = self.BASE * self.scale
        return QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s)

    def update_tilt(self, cursor_pos, dt):
        """Мышка рядом — стикер наклоняется к ней, как развёрнутая карточка. Вызывается каждый
        кадр из StickerSwarm._tick; возвращает True, если наклон заметно поменялся."""
        pos = self.mapFromGlobal(cursor_pos)
        sq = self.square()
        over = self.dying_since is None and sq.contains(QPointF(pos))
        if over:
            c = sq.center()
            gx = max(-1.0, min(1.0, (pos.x() - c.x()) / (sq.width() / 2)))
            gy = max(-1.0, min(1.0, (pos.y() - c.y()) / (sq.height() / 2)))
        else:
            gx = gy = 0.0
        goal = (gx, gy, 1.0 if over else 0.0)
        now = (self._tx, self._ty, self._lift)
        if all(abs(a - b) < 0.002 for a, b in zip(goal, now)):
            return False
        k = min(1.0, dt * 9.0)
        self._tx, self._ty, self._lift = (b + (a - b) * k for a, b in zip(goal, now))
        return True

    def paintEvent(self, event):
        now = time.monotonic()
        dt = min(0.1, now - self._pin_last)
        self._pin_last = now
        target = 1.0 if self.pinned else 0.0
        if target > self._pin_k:                       # разгорается 0.55 с, гаснет 0.35 с
            self._pin_k = min(target, self._pin_k + dt / 0.55)
        elif target < self._pin_k:
            self._pin_k = max(target, self._pin_k - dt / 0.35)
        k = self._pin_k
        e = k * k * (3.0 - 2.0 * k)

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        base_op = max(0.0, min(1.0, self.alpha))
        p.setOpacity(base_op)
        p.translate(self.width() / 2, self.height() / 2)
        p.rotate(self.tilt)
        p.scale(self.scale, self.scale)
        # объёмный наклон вслед за мышкой — тот же приём, что и у развёрнутой карточки
        tilt3d = QTransform()
        tilt3d.rotate(-self._tx * MAX_TILT, Qt.Axis.YAxis)
        tilt3d.rotate(self._ty * MAX_TILT, Qt.Axis.XAxis)
        lift_k = 1.0 + 0.05 * self._lift
        tilt3d.scale(lift_k, lift_k)
        p.setTransform(tilt3d, True)
        h = self.BASE / 2
        r = QRectF(-h, -h, self.BASE, self.BASE)
        p.setPen(Qt.PenStyle.NoPen)

        if e > 0.001:                     # пламя позади карточки
            pulse = 0.85 + 0.15 * math.sin(now * 7.0 + self.phase) + 0.06 * math.sin(now * 17.0 + self.phase * 2)
            glow = QRadialGradient(QPointF(0, -h * 0.25), h * 2.0)
            glow.setColorAt(0.30, QColor(255, 110, 0, int(120 * e * pulse)))
            glow.setColorAt(0.65, QColor(255, 60, 0, int(45 * e * pulse)))
            glow.setColorAt(1.0, QColor(255, 40, 0, 0))
            p.setBrush(glow)
            p.drawEllipse(QPointF(0, -h * 0.25), h * 2.0, h * 2.0)
            self._fire_pass(p, now, e, base_op, False)

        # торец стикера: слоистая "толщина", видна по краям, когда стикер наклонён
        dx, dy = self._tx * DEPTH * 0.6, self._ty * DEPTH * 0.6
        edge = QPainterPath()
        edge.addRoundedRect(r, 6, 6)
        for i in range(DEPTH, 0, -1):
            f = i / DEPTH
            p.setBrush(QColor(int(200 - 70 * f), int(203 - 70 * f), int(224 - 60 * f)))
            p.drawPath(edge.translated(dx * f, dy * f + 1.5 * f))
        # белая карточка; у горящей — тёплый оттенок и раскалённая кромка
        p.setBrush(QColor(0, 0, 0, 50))
        p.drawRoundedRect(r.translated(dx + 2, dy + 3), 6, 6)
        p.setBrush(QColor(255, int(255 - 12 * e), int(255 - 45 * e)))
        p.setPen(QPen(QColor(220, 220, 228), 1))
        p.drawRoundedRect(r, 6, 6)
        if e > 0.001:
            p.setBrush(Qt.BrushStyle.NoBrush)
            flick = 0.8 + 0.2 * math.sin(now * 11.0 + self.phase)
            for width, color in ((9, QColor(255, 90, 0, int(90 * e))),
                                 (4, QColor(255, 140, 0, int(220 * e * flick))),
                                 (1.5, QColor(255, 225, 90, int(255 * e)))):
                p.setPen(QPen(color, width))
                p.drawRoundedRect(r, 6, 6)
            self._fire_pass(p, now, e, base_op, True)      # язычки, лижущие кромку спереди
            p.setPen(Qt.PenStyle.NoPen)
            for x0, y0, period, ph, rise, amp, freq, size in self._sparks:     # искры летят вверх
                u = (now / period + ph) % 1.0
                a = min(1.0, u * 10.0) * (1.0 - u) ** 0.6 * e
                x = x0 + amp * math.sin(now * freq + ph * math.tau) * u * 1.6 + x0 * 0.12 * u
                y = y0 - rise * u
                rr = size * (1.0 - 0.5 * u)
                col = QColor(255, int(235 - 150 * u), int(90 - 70 * u), int(255 * a))
                p.setPen(QPen(col, rr * 0.9))
                p.drawLine(QPointF(x, y), QPointF(x - amp * 0.15, y + 5 * (1.0 - u)))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawEllipse(QPointF(x, y), rr, rr)

        # название
        p.setFont(self._font)
        flags = self._title_flags
        p.setPen(QColor(int(30 + 40 * e), int(30 - 15 * e), int(40 - 40 * e)))
        p.drawText(r.adjusted(9, 9, -9, -9), flags, self.title)

        if self._lift > 0.001:               # блик, что скользит по стикеру, как у карточки
            spot = QPointF(-h * 0.9 * self._tx, -h * 0.9 * self._ty)
            glare = QRadialGradient(spot, self.BASE * 0.9)
            glare.setColorAt(0.0, QColor(255, 255, 255, int(95 * self._lift)))
            glare.setColorAt(0.5, QColor(150, 190, 255, int(30 * self._lift)))
            glare.setColorAt(1.0, QColor(150, 190, 255, 0))
            clip = QPainterPath()
            clip.addRoundedRect(r, 6, 6)
            p.save()
            p.setClipPath(clip)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glare)
            p.drawRect(r)
            p.restore()

    def _fire_pass(self, p, now, e, base_op, front):
        """Огонь из мягких светящихся частиц (сложение цветов — как настоящее пламя).
        front=False — основной огонь позади карточки, True — низкие язычки поверх кромки."""
        sprites = _fire_sprites()
        top = len(sprites) - 1
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for x0, y0, period, ph, size, rise, lean, amp, freq in self._fire:
            u = (now / period + ph) % 1.0
            if front and u > 0.2:
                continue
            a = min(1.0, u * 7.0) * (1.0 - u) ** 0.7 * e * (0.45 if front else 1.0)
            if a < 0.01:
                continue
            x = x0 + lean * u + amp * math.sin(now * freq + ph * math.tau) * u
            y = y0 - rise * u ** 0.85
            rad = size * (1.0 - 0.62 * u)
            p.setOpacity(base_op * min(1.0, a))
            p.drawPixmap(QRectF(x - rad * 0.8, y - rad * 1.3, rad * 1.6, rad * 2.6),
                         sprites[min(top, int(u * (top + 1)))], QRectF(0, 0, 64, 64))
        p.restore()

    def mousePressEvent(self, e):
        if self.dying_since is not None or not self.square().contains(e.position()):
            return
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self)
        elif e.button() == Qt.MouseButton.RightButton:
            self.pinned = not self.pinned
            self.update()


class StickerSwarm(QObject):
    """Держит до N стикеров вокруг питомца: новые прилетают кометой по очереди,
    когда мест нет, комета нового разбивает самый старый на осколки."""

    HARD_MAX = 5            # больше стикеров на экране не бывает
    APPEAR_SEC = 0.7        # за сколько стикер раскрывается после прилёта кометы

    def __init__(self, anchor, screen_rect, max_count=5):
        super().__init__()
        self.anchor = anchor            # функция -> (x, y, рост) центра питомца
        self.screen_rect = screen_rect  # функция -> (left, top, right, bottom)
        self.max_count = min(self.HARD_MAX, max_count)
        self.items = []
        self.shards = []      # разлетающиеся осколки разбитых стикеров
        self.pending = collections.deque(maxlen=10)
        self.cards = []
        self.last_spawn = 0.0
        self._t = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._tick)

    def add(self, title, short, detail, url):
        if any(s.title == title for s in self.items) or any(p[0] == title for p in self.pending):
            return
        self.pending.append((title, short, detail, url))
        if not self.timer.isActive():
            self._t = time.monotonic()
            self.timer.start()

    def clear(self):
        self.pending.clear()
        now = time.monotonic()
        for s in list(self.items):
            if s.comet is not None and not s.comet.landed():
                self._remove(s)             # ещё летит — убираем сразу
            elif s.dying_since is None:
                s.dying_since = now

    def _drop_comet(self, s):
        if s.comet is not None:
            s.comet.close()
            s.comet.deleteLater()
            s.comet = None

    def _remove(self, s):
        self._drop_comet(s)
        self.items.remove(s)
        s.close()
        s.deleteLater()

    def _make_room(self, now):
        """(True, None) — есть свободное место; (True, стикер) — новый разобьёт этот стикер;
        (False, None) — пока некуда."""
        staying = [x for x in self.items if x.victim is None]
        if len(staying) < self.max_count:
            return True, None
        # закреплённые (ПКМ, горящие), ещё летящие и уже выбранные целью не трогаем
        taken = [x.victim for x in self.items if x.victim is not None]
        free = [x for x in staying if not x.pinned and x.dying_since is None
                and x.comet is None and x not in taken]
        if not free:
            return False, None
        return True, min(free, key=lambda x: x.born)

    def _smash(self, s, now):
        """Комета долетела до старого стикера: он раскалывается, новый встаёт на его место."""
        old = s.victim
        s.victim = None
        if old not in self.items:
            return
        s.angle = old.angle
        cx, cy = self._center(old)
        sx, sy = s.comet.start
        self.shards.append(Shatter(old.grab(), old.square().width(), (cx, cy), (cx - sx, cy - sy)))
        self._remove(old)

    # Стикеры идут по кругу (чуть сплюснутому овалу) вокруг питомца, медленно по
    # часовой стрелке, на равном расстоянии друг от друга — не налезают.
    ORBIT_SPEED = 0.22      # рад/с: полный круг примерно за 28 секунд

    def _orbit(self):
        """Центр и радиусы круга. Если внизу экран кончается — круг приподнимается,
        чтобы нижние стикеры не сплющивались о край."""
        cx, cy, body = self.anchor()
        n = max(1, sum(1 for x in self.items if x.dying_since is None and x.victim is None))
        # радиус такой, чтобы стикеры по кругу не касались друг друга
        need = n * InfoSticker.BASE * 1.25 / (2 * math.pi)
        r = max(body * 0.95, need, InfoSticker.BASE * 1.1)
        rx, ry = r * 1.12, r * 0.88
        left, top, right, bottom = self.screen_rect()
        half = InfoSticker.BASE * 0.7
        cy = min(cy, bottom - ry - half)
        cy = max(cy, top + ry + half)
        return cx, cy, rx, ry

    def _spawn(self, data, now, victim=None):
        s = InfoSticker(*data)
        s.angle = None            # место на круге выставится в _tick
        s.clicked.connect(self._open_card)
        s.victim = victim
        if victim is None:
            self.items.append(s)
        else:                        # встанет на то же место по кругу
            self.items.insert(self.items.index(victim) + 1, s)
        self.last_spawn = now
        s.comet = None
        cx, cy = self._tick_one_layout(now, 0.0)
        self._place(s, cx, cy)
        # сам стикер пока спрятан: сначала на его место летит комета
        s.comet = Comet(self.screen_rect(), self._center(s))

    @staticmethod
    def _center(s):
        return s.x() + s.width() / 2, s.y() + s.height() / 2

    def _open_card(self, s):
        card = InfoCard(s.title, s.short, s.detail, s.url)
        left, top, right, bottom = self.screen_rect()
        g = s.geometry()
        x = g.right() + 8
        if x + card.width() > right:
            x = g.left() - card.width() - 8
        y = g.top()
        # не накрывать уже открытые окна
        for c in list(self.cards):
            try:
                if c.isVisible() and abs(c.x() - x) < 30 and abs(c.y() - y) < 30:
                    y += 36
            except RuntimeError:
                self.cards.remove(c)
        x = max(left, min(right - card.width(), x))
        y = max(top, min(bottom - card.height(), y))
        card.move(int(x), int(y))
        card.show()
        self.cards.append(card)

    def _place(self, s, cx, cy):
        left, top, right, bottom = self.screen_rect()
        x = cx + s.ox - s.width() / 2
        y = cy + s.oy - s.height() / 2
        x = max(left, min(right - s.width(), x))
        y = max(top, min(bottom - s.height(), y))
        s.move(int(round(x)), int(round(y)))

    def _tick_one_layout(self, now, dt):
        self.base_angle = getattr(self, "base_angle", -math.pi / 2) + self.ORBIT_SPEED * dt
        cx, cy, rx, ry = self._orbit()
        alive = [x for x in self.items if x.dying_since is None and x.victim is None]
        n = max(1, len(alive))
        for i, s in enumerate(alive):
            target = self.base_angle + i * 2 * math.pi / n
            if s.angle is None:
                s.angle = target
            else:
                # плавно доезжает до своего места (когда стикер пришёл или ушёл)
                diff = (target - s.angle + math.pi) % (2 * math.pi) - math.pi
                s.angle += diff * min(1.0, dt * 1.2)
        for s in self.items:
            if s.victim is not None:
                continue
            if s.dying_since is not None:
                s.angle += self.ORBIT_SPEED * dt   # уходящий тоже плывёт по кругу
            # круг не идеальный: радиус чуть "дышит" у каждого стикера по-своему
            wob = 1.0 + 0.05 * math.sin((now - s.born) * 0.5 + s.phase)
            s.ox = math.cos(s.angle) * rx * wob
            s.oy = math.sin(s.angle) * ry * wob
        for s in self.items:
            if s.victim is not None:           # комета целится в старый стикер
                s.ox, s.oy = s.victim.ox, s.victim.oy
        return cx, cy

    @staticmethod
    def _repaint_if_needed(s):
        """Передвинуть окно дёшево, а перерисовать — дорого. Обычный стикер перерисовываем,
        только когда заметно изменился размер/прозрачность, горящий — каждый кадр."""
        if s.pinned or s._pin_k > 0.0:
            s._paint_key = None          # после тушения стикер перерисуется обычным
            s.update()
            return
        key = (round(s.scale * s.BASE * 1.25), round(s.alpha * 40))
        if key != getattr(s, "_paint_key", None):
            s._paint_key = key
            s.update()

    def _tick(self):
        now = time.monotonic()
        dt = min(0.1, now - self._t)
        self._t = now
        cursor = QCursor.pos()
        for s in list(self.items):
            # старый успели закрепить, пока комета летела — не разбиваем, новый подождёт
            if s.victim is not None and s.victim.pinned:
                self.pending.appendleft((s.title, s.short, s.detail, s.url))
                self._remove(s)
        if self.pending and now - self.last_spawn >= 0.6:
            ready, victim = self._make_room(now)
            if ready:
                self._spawn(self.pending.popleft(), now, victim)
        cx, cy = self._tick_one_layout(now, dt)
        for s in list(self.items):
            # размер плавно и медленно увеличивается/уменьшается
            breathe = 0.9 + 0.1 * math.sin((now - s.born) * s.pulse * 0.9 + s.phase)
            if s.comet is not None and not s.comet.landed():
                self._place(s, cx, cy)
                s.comet.step(now, self._center(s))
                if not s.comet.landed():
                    continue
                if s.victim is not None:
                    self._smash(s, now)
                s.born = now                # долетела — стикер начинает раскрываться
                s.scale, s.alpha = 0.15, 0.0
                s.show()
                s.comet.raise_()
            t_in = min(1.0, (now - s.born) / self.APPEAR_SEC)
            v = t_in - 1.0
            k_in = 1.0 + 2.7 * v ** 3 + 1.7 * v ** 2     # раскрывается с лёгким "отскоком"
            a_in = min(1.0, t_in * 2.5)
            if s.dying_since is not None:
                t_out = 1.0 - (now - s.dying_since) / 0.9
                if t_out <= 0:
                    self._remove(s)
                    continue
                k_out = t_out * t_out * (3 - 2 * t_out)
            else:
                k_out = 1.0
            s.scale = breathe * (0.15 + 0.85 * k_in) * (0.4 + 0.6 * k_out)
            s.alpha = a_in * k_out
            self._place(s, cx, cy)
            self._repaint_if_needed(s)
            if s.update_tilt(cursor, dt):            # наклон к мышке — перерисовать отдельно
                s.update()
            if s.comet is not None:                      # догорающая вспышка
                s.comet.step(now, self._center(s))
                if s.comet.finished(now):
                    self._drop_comet(s)
        for w in list(self.shards):
            if w.finished(now):
                self.shards.remove(w)
                w.close()
                w.deleteLater()
            else:
                w.update()
        if not self.items and not self.pending and not self.shards:
            self.timer.stop()


# ----------------------------------------------------------------------------
# Кубики глитча: после перехода анимации рассыпаются по полу
# ----------------------------------------------------------------------------
class _Cube:
    __slots__ = ("x", "y", "vx", "vy", "a", "w", "s", "color", "t", "delay", "rest",
                 "bounces", "grounded", "fy", "fl", "fr", "ta", "rest_t", "hold",
                 "fade", "flash", "kind", "life")

    def __init__(self, x, y, vx, vy, s, color, delay=0.0, kind=0, life=0.0, tile=False):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.s = s
        self.color = color
        self.delay = delay
        self.kind = kind            # 0 — кубик, 1 — искра от удара
        self.life = life
        self.a = 0.0 if tile else random.uniform(0.0, math.tau)
        self.w = random.uniform(-14.0, 14.0)      # угловая скорость, рад/с
        self.t = 0.0
        self.rest = random.uniform(0.26, 0.5)     # упругость отскока
        self.bounces = 0
        self.grounded = False
        self.fy = self.fl = self.fr = 0.0
        self.ta = 0.0                              # угол, в который кубик ляжет плашмя
        self.rest_t = 0.0
        self.hold = random.uniform(0.55, 1.3)      # сколько лежит до исчезновения
        self.fade = 0.0
        self.flash = 0.0
