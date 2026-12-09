import math
import random
import time
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtCore import QLineF, QPointF, QRect, QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import QWidget
from .config import DEBRIS_GLOW_LIMIT, GRAVITY
from .i18n import T
from .cards import _Cube


class GlitchDebris(QWidget):
    """Прозрачный оверлей без реакции на мышь. Кубики, которые мигали на питомце во
    время глитча, превращаются в настоящие частицы: разлетаются, падают с гравитацией,
    отскакивают, кувыркаются, ложатся плашмя на пол (или на крышу окна) и затем
    исчезают с глитч-мерцанием. Пока кубики лежат, следующий переход может добавить
    новую порцию — оверлей просто принимает её."""
    GRAVITY = 2600.0   # px/с²
    FADE = 0.38        # длительность исчезновения, с

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.parts = []
        self.floors = []
        self._area = None
        self._follow = None      # функция -> (x, y) окна питомца: ждущие кубики едут вместе с ним
        self._fpos = None
        self._last = time.perf_counter()
        self._rng = random.Random()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(22)
        self._timer.timeout.connect(self._tick)

    def burst(self, cubes, floors, area, follow=None):
        """cubes — список _Cube в глобальных логических координатах;
        floors — [(левый_x, y, правый_x)] поверхности, на которые можно упасть;
        area — QRect, внутри которого живёт эффект."""
        self.floors = floors
        if self._area is None or not self.parts:
            self._area = QRect(area)
        else:
            self._area = self._area.united(area)
        if self.geometry() != self._area:
            self.setGeometry(self._area)
        self.parts.extend(cubes)
        self._follow = follow
        self._fpos = follow() if follow else None
        self._last = time.perf_counter()
        if not self.isVisible():
            self.show()
        self.raise_()
        if not self._timer.isActive():
            self._timer.start()

    @staticmethod
    def _ext(c):
        """Половина высоты повёрнутого кубика — расстояние от центра до пола."""
        return c.s * 0.5 * (abs(math.cos(c.a)) + abs(math.sin(c.a)))

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.04, now - self._last)
        self._last = now
        if dt <= 0.0:
            return
        if self._follow is not None and self._fpos is not None:
            fx, fy = self._follow()
            mx, my = fx - self._fpos[0], fy - self._fpos[1]
            self._fpos = (fx, fy)
            if mx or my:
                for c in self.parts:
                    if c.delay > 0.0 and c.kind == 0:
                        c.x += mx
                        c.y += my
        self._step(dt)
        if not self.parts:
            self._timer.stop()
            self.hide()
            self._area = None
            return
        self.update()

    def _land(self, c, floor, spawned):
        rng = self._rng
        fl, fy, fr = floor
        impact = c.vy
        c.y = fy - self._ext(c)
        c.bounces += 1
        c.fl, c.fy, c.fr = fl, fy, fr
        if impact > 170.0:
            c.flash = 1.0
            for _ in range(2 if impact > 520.0 else 1):   # искры от удара
                spawned.append(_Cube(c.x + rng.uniform(-c.s, c.s), fy - 1.0,
                                     rng.uniform(-120.0, 120.0) + c.vx * 0.3,
                                     -rng.uniform(80.0, 230.0), 2.0, c.color,
                                     kind=1, life=rng.uniform(0.16, 0.3)))
        c.vx *= 0.82
        vy_new = -impact * c.rest
        if abs(vy_new) < 95.0 or c.bounces >= 4:
            c.grounded = True
            c.vy = 0.0
            c.w = 0.0
            c.ta = round(c.a / (math.pi / 2.0)) * (math.pi / 2.0)
            c.rest_t = 0.0
        else:
            c.vy = vy_new
            # кубик катится: вращение связано с горизонтальной скоростью
            c.w = c.vx / max(2.0, c.s * 0.5) * 0.55 + rng.gauss(0.0, 3.0)

    def _step(self, dt):
        area = self._area
        if area is None:
            return
        left, right = area.left() + 1.0, area.right() - 1.0
        bottom = float(area.bottom()) + 60.0
        keep, spawned = [], []
        for c in self.parts:
            if c.delay > 0.0:
                c.delay -= dt
                keep.append(c)
                continue
            c.t += dt
            if c.kind == 1:                      # искра
                c.vy += self.GRAVITY * 0.6 * dt
                c.x += c.vx * dt
                c.y += c.vy * dt
                if c.t < c.life:
                    keep.append(c)
                continue
            if c.flash > 0.0:
                c.flash = max(0.0, c.flash - 7.0 * dt)
            if c.fade > 0.0:
                c.fade += dt
                if c.fade >= self.FADE:
                    continue
            if c.grounded:
                c.vx *= math.exp(-11.0 * dt)      # трение о пол
                if abs(c.vx) < 4.0:
                    c.vx = 0.0
                c.x += c.vx * dt
                c.a += (c.ta - c.a) * min(1.0, 18.0 * dt)   # ложится плашмя
                c.y = c.fy - self._ext(c)
                c.rest_t += dt
                if not (c.fl <= c.x <= c.fr):     # сполз с края крыши окна — падает дальше
                    c.grounded = False
                    c.bounces = 0
                elif c.rest_t > c.hold and c.fade == 0.0:
                    c.fade = 1e-6
            else:
                c.vy += self.GRAVITY * dt
                c.vx *= 1.0 - 0.3 * dt            # лёгкое сопротивление воздуха
                c.a += c.w * dt
                prev_bottom = c.y + self._ext(c)
                c.x += c.vx * dt
                c.y += c.vy * dt
                if c.x < left:
                    c.x, c.vx = left, abs(c.vx) * 0.5
                elif c.x > right:
                    c.x, c.vx = right, -abs(c.vx) * 0.5
                new_bottom = c.y + self._ext(c)
                if c.vy > 0.0:
                    best = None
                    for fl, fy, fr in self.floors:
                        if fl <= c.x <= fr and prev_bottom <= fy + 1.0 and new_bottom >= fy:
                            if best is None or fy < best[1]:
                                best = (fl, fy, fr)
                    if best is not None:
                        self._land(c, best, spawned)
                if c.y > bottom:
                    continue                      # улетел за область
                if c.t > 5.0 and c.fade == 0.0:
                    c.fade = 1e-6
            keep.append(c)
        keep.extend(spawned)
        self.parts = keep

    def paintEvent(self, event):
        area = self._area
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if area is None:
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(-area.x(), -area.y())
        p.setPen(Qt.PenStyle.NoPen)
        fancy = len(self.parts) <= DEBRIS_GLOW_LIMIT   # много кубиков — без дорогих эффектов
        for c in self.parts:
            if c.delay > 0.0 and c.kind == 0:     # ещё стоит в силуэте: плоский квадрат цвета пикселя
                p.fillRect(QRectF(c.x - c.s / 2.0, c.y - c.s / 2.0, c.s + 0.5, c.s + 0.5),
                           QColor(c.color))
                continue
            if c.kind == 1:                       # искра
                col = QColor(c.color)
                col.setAlphaF(max(0.0, 1.0 - c.t / max(0.01, c.life)) * 0.9)
                p.fillRect(QRectF(c.x - 1.0, c.y - 1.0, 2.0, 2.0), col)
                continue
            alpha, scale = 1.0, 1.0
            if c.fade > 0.0:
                f = c.fade / self.FADE
                flick = 0.25 if int(c.fade * 45.0) % 2 == 0 else 1.0   # глитч-мерцание
                alpha = (1.0 - f) * flick
                scale = 1.0 - 0.35 * f
            s = c.s * scale
            speed = math.hypot(c.vx, c.vy)
            if fancy and speed > 380.0 and not c.grounded:  # короткий шлейф быстрых кубиков
                tc = QColor(c.color)
                tc.setAlphaF(min(0.35, speed / 2400.0) * alpha)
                pen = QPen(tc)
                pen.setWidthF(s * 0.7)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                p.drawLine(QPointF(c.x - c.vx * 0.035, c.y - c.vy * 0.035), QPointF(c.x, c.y))
                p.setPen(Qt.PenStyle.NoPen)
            glow = min(1.0, speed / 700.0) * 0.22 + c.flash * 0.4
            if fancy and glow > 0.02:             # мягкое свечение в полёте и при ударе
                gc = QColor(c.color)
                gc.setAlphaF(min(1.0, glow * alpha))
                p.setBrush(gc)
                p.drawEllipse(QPointF(c.x, c.y), s * 1.1, s * 1.1)
            p.save()
            p.translate(c.x, c.y)
            p.rotate(math.degrees(c.a))
            col = QColor(c.color)
            col.setAlphaF(max(0.0, alpha))
            p.setBrush(col)
            p.drawRect(QRectF(-s / 2.0, -s / 2.0, s, s))
            hl = QColor(255, 255, 255, int(255 * 0.35 * max(0.0, alpha)))   # блик грани
            p.setBrush(hl)
            p.drawRect(QRectF(-s / 2.0, -s / 2.0, s * 0.55, s * 0.55))
            if c.flash > 0.0:
                fc = QColor(255, 255, 255, int(255 * 0.75 * c.flash * max(0.0, alpha)))
                p.setBrush(fc)
                p.drawRect(QRectF(-s / 2.0, -s / 2.0, s, s))
            p.restore()
        p.end()


# ----------------------------------------------------------------------------
# Верёвка для лазания по стенке окна
# ----------------------------------------------------------------------------
class ClimbRope(QWidget):
    """Верёвка, по которой питомец лезет вверх по стенке окна.

    Настоящая физика (цепочка точек с постоянной длиной звеньев, гравитация, трение об пол):
      * сверху, у края окна, верёвку сбрасывают — она разворачивается вниз и повисает ровно;
      * конец, который не влез, ложится на пол свободной петлёй;
      * пока питомец лезет, она проходит у него через руки: точка хвата берётся из кадров
        анимации «climb» (где у кадра руки), а сама рука скользит по верёвке вверх;
      * когда он залез — верёвка отпускается, чуть качается и подтягивается наверх.
    Окошко прозрачное, без реакции на мышь, лежит под питомцем (руки закрывают верёвку)."""
    SEG = 9.0            # длина одного звена, px
    DROP_TIME = 1.0      # за сколько секунд верёвка разворачивается вниз
    RELEASE_HOLD = 0.9   # сколько секунд висит после того, как питомец залез
    RETRACT_TIME = 0.8   # за сколько секунд подтягивается наверх
    PULL_TIME = 0.7      # то же, если верёвку затянули наверх из-за меню по ПКМ
    SUB = 1.0 / 120.0    # шаг физики

    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.active = False
        self.mode = "off"        # off / drop (разворачивается) / hang (висит) / release / retract
        self.n = 0               # сколько всего точек
        self.alive = 0           # сколько точек уже сброшено
        self.qx, self.qy = [], []   # где точки сейчас
        self.rx, self.ry = [], []   # где были на прошлом шаге (так считается скорость)
        self.ax = self.ay = 0.0     # точка привязки наверху
        self.seg = self.SEG
        self.width_px = 5.0
        self.floor = 0.0
        self.gx = self.gy = 0       # левый верхний угол окошка на экране
        self.t_mode = 0.0
        self.feed = 0.0
        self.acc = 0.0
        self.hx = self.hy = None    # сглаженная точка хвата
        self.retract_time = self.RETRACT_TIME
        self.pulled = False         # верёвку резко затягивают наверх (открыли меню по ПКМ)

    # ------------------------------------------------------------------ жизнь
    def start(self, ax, ay, length, floor_y, width):
        """Сбросить верёвку: привязана в (ax, ay), длина length, внизу пол floor_y."""
        self.ax, self.ay = float(ax), float(ay)
        self.n = max(6, int(length / self.SEG) + 1)
        self.seg = length / (self.n - 1)
        self.qx = [self.ax] * self.n
        self.qy = [self.ay] * self.n
        self.rx = [self.ax] * self.n
        self.ry = [self.ay] * self.n
        self.alive = 2
        v0 = length / self.DROP_TIME
        self.ry[1] = self.ay - v0 * 0.6 * self.SUB
        self.floor = float(floor_y)
        self.width_px = float(width)
        self.mode = "drop"
        self.t_mode = 0.0
        self.feed = 0.0
        self.acc = 0.0
        self.hx = self.hy = None
        self.retract_time = self.RETRACT_TIME
        self.pulled = False
        body = float(self.pet.cfg["body_height"])
        half = max(120.0, body * 0.9)
        top = self.ay - 14.0
        self.gx = int(self.ax - half)
        self.gy = int(top)
        self.setGeometry(self.gx, self.gy, int(2 * half), int(self.floor + 18.0 - top))
        self.active = True
        self.show()
        self.pet.raise_()          # питомец поверх верёвки

    def release(self):
        """Питомец больше не держится: верёвка повисит и подтянется наверх."""
        if self.active and self.mode in ("drop", "hang"):
            self.mode = "release"
            self.t_mode = 0.0
            self.hx = self.hy = None

    def pull_up(self):
        """Верёвку сразу затягивают наверх (без паузы): нижний конец быстро ползёт вверх,
        к концу всё быстрее, как будто кто-то выбирает её сверху."""
        if not self.active or self.mode in ("retract", "off"):
            return
        self.mode = "retract"
        self.pulled = True
        self.retract_time = self.PULL_TIME
        self.t_mode = 0.0
        self.feed = 0.0
        self.hx = self.hy = None
        # лёгкий рывок вверх, чтобы не просто «таяла», а именно подтягивалась
        for i in range(1, self.alive):
            self.ry[i] += 1.2 * self.SUB * 60.0 * min(1.0, i / max(1.0, self.alive - 1.0))

    def stop(self):
        self.active = False
        self.mode = "off"
        self.pulled = False
        self.hide()

    # ------------------------------------------------------------------ физика
    def step(self, dt, grip):
        """dt — секунды с прошлого тика. grip — (x, y) где у питомца руки, или None."""
        if not self.active:
            return
        dt = max(0.0, min(0.05, dt))
        self.t_mode += dt
        if self.mode == "release" and self.t_mode >= self.RELEASE_HOLD:
            self.mode = "retract"
            self.t_mode = 0.0
        # плавная точка хвата: руки двигаются кадрами, а верёвка не должна дёргаться
        if grip is None or self.mode not in ("drop", "hang"):
            self.hx = self.hy = None
            grip_pt = None
        else:
            if self.hx is None:
                self.hx, self.hy = grip
            else:
                k = 1.0 - math.exp(-18.0 * dt)
                self.hx += (grip[0] - self.hx) * k
                self.hy += (grip[1] - self.hy) * k
            grip_pt = (self.hx, self.hy)

        if self.mode == "drop":
            self.feed += dt * self.n / self.DROP_TIME
            v0 = self.n * self.seg / self.DROP_TIME
            while self.alive < self.n and self.feed >= 1.0:
                self.feed -= 1.0
                i = self.alive
                self.qx[i], self.qy[i] = self.ax, self.ay
                # новое звено выпускается вниз, с лёгким разбросом в стороны — хвост ляжет не стопкой
                self.rx[i] = self.ax - random.uniform(-0.5, 0.5)
                self.ry[i] = self.ay - v0 * 0.6 * self.SUB
                self.alive += 1
            if self.alive >= self.n:
                self.mode = "hang"
                self.t_mode = 0.0
        elif self.mode == "retract":
            rate = self.n / self.retract_time
            if self.pulled:
                rate *= 1.0 + 1.2 * min(1.0, self.t_mode / self.retract_time)   # разгоняется к концу
            self.feed += dt * rate
            while self.feed >= 1.0 and self.alive > 1:
                self.feed -= 1.0
                self.alive -= 1
                i = self.alive
                self.qx[i] = self.rx[i] = self.ax
                self.qy[i] = self.ry[i] = self.ay
            if self.alive <= 2:
                self.stop()
                return

        self.acc += dt
        steps = 0
        while self.acc >= self.SUB and steps < 6:
            self.acc -= self.SUB
            steps += 1
            self._substep(self.SUB, grip_pt)
        self.update()

    def _substep(self, h, grip):
        qx, qy, rx, ry = self.qx, self.qy, self.rx, self.ry
        m = self.alive
        g = GRAVITY * 0.85 * h * h
        damp = 0.993
        for i in range(1, m):
            x, y = qx[i], qy[i]
            vx = (x - rx[i]) * damp
            vy = (y - ry[i]) * damp
            rx[i], ry[i] = x, y
            qx[i] = x + vx
            qy[i] = y + vy + g
        seg = self.seg
        ax, ay = self.ax, self.ay
        floor = self.floor
        # какая точка верёвки сейчас в руках (самая близкая по высоте к рукам)
        gk = None
        if grip is not None:
            best = 1e9
            for i in range(1, m):
                dy = abs(qy[i] - grip[1])
                if dy < best:
                    best = dy
                    gk = i
            if best > seg * 2.5:
                gk = None          # верёвка до рук ещё не долетела
        for _ in range(9):
            qx[0], qy[0] = ax, ay
            for i in range(m - 1):
                dx = qx[i + 1] - qx[i]
                dy = qy[i + 1] - qy[i]
                d = math.sqrt(dx * dx + dy * dy)
                if d < 1e-6:
                    continue
                diff = (d - seg) / d
                if i == 0:
                    qx[1] -= dx * diff
                    qy[1] -= dy * diff
                else:
                    hx_, hy_ = dx * diff * 0.5, dy * diff * 0.5
                    qx[i] += hx_
                    qy[i] += hy_
                    qx[i + 1] -= hx_
                    qy[i + 1] -= hy_
            if gk is not None:
                # руки держат верёвку: она проходит ровно через них (по горизонтали),
                # а вдоль верёвки рука свободно скользит
                for idx, w in ((gk, 1.0), (gk - 1, 0.6), (gk + 1, 0.6)):
                    if 1 <= idx < m:
                        shift = (grip[0] - qx[idx]) * w
                        qx[idx] += shift
                        rx[idx] += shift
            for i in range(1, m):
                if qy[i] > floor:
                    qy[i] = floor
                    # трение об пол: гасим скорость вдоль пола и вниз
                    rx[i] = qx[i] - (qx[i] - rx[i]) * 0.55
                    ry[i] = qy[i]

    # ----------------------------------------------------------------- рисование
    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if not self.active or self.alive < 2:
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(-self.gx, -self.gy)
        w = self.width_px
        pts = [(self.qx[i], self.qy[i]) for i in range(self.alive)]
        # один проход сглаживания (срезаем углы ломаной) — верёвка гнётся плавно
        sm = [pts[0]]
        for i in range(len(pts) - 1):
            (x0, y0), (x1, y1) = pts[i], pts[i + 1]
            sm.append((x0 * 0.75 + x1 * 0.25, y0 * 0.75 + y1 * 0.25))
            sm.append((x0 * 0.25 + x1 * 0.75, y0 * 0.25 + y1 * 0.75))
        sm.append(pts[-1])
        path = QPainterPath()
        path.moveTo(sm[0][0], sm[0][1])
        for x, y in sm[1:]:
            path.lineTo(x, y)

        def stroke(color, width, shift=(0.0, 0.0)):
            pen = QPen(color)
            pen.setWidthF(width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPath(path.translated(shift[0], shift[1]) if shift != (0.0, 0.0) else path)

        stroke(QColor(0, 0, 0, 60), w + 2.0, (2.5, 1.5))      # тень на воздухе/стене
        stroke(QColor(78, 55, 33), w)                           # тёмный край
        stroke(QColor(152, 118, 74), w * 0.74)                  # основной цвет пеньки
        stroke(QColor(190, 156, 104), w * 0.3, (-w * 0.12, 0.0))  # блик вдоль

        # витые пряди: короткие косые штрихи поперёк верёвки, шаг по длине
        step = max(2.6, w * 0.8)
        dark, light = [], []
        cum = 0.0
        target = 0.0
        for k in range(len(sm) - 1):
            x0, y0 = sm[k]
            x1, y1 = sm[k + 1]
            seg_len = math.hypot(x1 - x0, y1 - y0)
            if seg_len < 1e-6:
                continue
            tx, ty = (x1 - x0) / seg_len, (y1 - y0) / seg_len
            nx, ny = -ty, tx
            while target <= cum + seg_len:
                u = target - cum
                cx, cy = x0 + tx * u, y0 + ty * u
                a, b = w * 0.46, w * 0.34
                dark.append(QLineF(cx - nx * a - tx * b, cy - ny * a - ty * b,
                                   cx + nx * a + tx * b, cy + ny * a + ty * b))
                off = step * 0.5
                lx, ly = cx + tx * off, cy + ty * off
                light.append(QLineF(lx - nx * a * 0.8 - tx * b * 0.8, ly - ny * a * 0.8 - ty * b * 0.8,
                                    lx + nx * a * 0.8 + tx * b * 0.8, ly + ny * a * 0.8 + ty * b * 0.8))
                target += step
            cum += seg_len
        pen = QPen(QColor(66, 45, 26, 210))
        pen.setWidthF(max(1.0, w * 0.2))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.drawLines(dark)
        pen = QPen(QColor(218, 186, 134, 150))
        pen.setWidthF(max(1.0, w * 0.15))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.drawLines(light)

        # узел на привязке и растрёпанный конец
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(70, 49, 29))
        p.drawEllipse(QPointF(self.ax, self.ay + w * 0.3), w * 1.05, w * 0.85)
        p.setBrush(QColor(150, 116, 72))
        p.drawEllipse(QPointF(self.ax - w * 0.2, self.ay + w * 0.1), w * 0.5, w * 0.35)
        ex, ey = pts[-1]
        p.setBrush(QColor(196, 166, 116))
        p.drawEllipse(QPointF(ex, ey), w * 0.5, w * 0.5)
        p.end()


class ModePicker(QWidget):
    """Два квадратика над питомцем после двойного клика: «Заметка» (дощечка для рисования) и «Стикер»."""
    chosen = pyqtSignal(str)          # "note" или "sticker"
    TILE, GAP, MARGIN = 104, 16, 10

    def __init__(self):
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
        self.resize(self.MARGIN * 2 + self.TILE * 2 + self.GAP, self.MARGIN * 2 + self.TILE)
        self._hover = -1
        self.font_t = QFont("Segoe UI", 11)
        self.font_t.setWeight(QFont.Weight.Bold)

    def _tile_rect(self, i):
        return QRectF(self.MARGIN + i * (self.TILE + self.GAP), self.MARGIN, self.TILE, self.TILE)

    def _hit(self, pos):
        for i in (0, 1):
            if self._tile_rect(i).contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, event):
        h = self._hit(event.position())
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            h = self._hit(event.position())
            if h >= 0:
                self.chosen.emit("note" if h == 0 else "sticker")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        labels = (T("Заметка"), T("Стикер"))
        for i in (0, 1):
            r = self._tile_rect(i)
            hot = (i == self._hover)
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0.0, QColor(36, 30, 62, 240) if hot else QColor(28, 33, 43, 235))
            g.setColorAt(1.0, QColor(24, 16, 46, 240) if hot else QColor(18, 22, 30, 235))
            p.setBrush(g)
            p.setPen(QPen(QColor(190, 60, 255) if hot else QColor(120, 40, 255, 190), 2.4 if hot else 1.8))
            p.drawRoundedRect(r, 16, 16)
            # значок
            cx, cy = r.center().x(), r.top() + 40
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(235, 225, 255), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            if i == 0:                                   # заметка: карандашная волна
                path = QPainterPath()
                path.moveTo(cx - 24, cy + 8)
                path.cubicTo(cx - 14, cy - 22, cx - 4, cy + 28, cx + 6, cy - 4)
                path.cubicTo(cx + 12, cy - 16, cx + 18, cy - 2, cx + 24, cy - 10)
                p.drawPath(path)
            else:                                        # стикер: квадрат с загнутым уголком
                x0, y0, x1, y1 = cx - 22, cy - 22, cx + 22, cy + 22
                path = QPainterPath()
                path.moveTo(x0 + 6, y0)
                path.lineTo(x1 - 14, y0)
                path.lineTo(x1, y0 + 14)
                path.lineTo(x1, y1 - 6)
                path.quadTo(x1, y1, x1 - 6, y1)
                path.lineTo(x0 + 6, y1)
                path.quadTo(x0, y1, x0, y1 - 6)
                path.lineTo(x0, y0 + 6)
                path.quadTo(x0, y0, x0 + 6, y0)
                p.drawPath(path)
                p.drawLine(QPointF(x1 - 14, y0), QPointF(x1 - 14, y0 + 14))
                p.drawLine(QPointF(x1 - 14, y0 + 14), QPointF(x1, y0 + 14))
            p.setPen(QColor(255, 243, 214))
            p.setFont(self.font_t)
            p.drawText(QRectF(r.left(), r.bottom() - 34, r.width(), 28),
                       Qt.AlignmentFlag.AlignCenter, labels[i])
        p.end()
