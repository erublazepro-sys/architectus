"""Шар отдельно от помощника. Зажать и трясти — новый ответ, вести плавно — перенести, ПКМ — закрыть."""
import math
import sys

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF,
                         QRadialGradient, QTransform)
from PyQt6.QtWidgets import QApplication

from shar import ActionSound, ParkourBall


# ------------------------------------------------------------------ объёмная фигурка (20 граней)
def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(a):
    n = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def _build_die():
    """Икосаэдр, повёрнутый так, что одна грань смотрит на нас остриём вниз. Длина ребра = 1."""
    g = (1.0 + 5.0 ** 0.5) / 2.0
    v = []
    for a in (-1.0, 1.0):
        for b in (-g, g):
            v += [(0.0, a, b), (a, b, 0.0), (b, 0.0, a)]

    def near(i, j):
        return abs(sum((v[i][k] - v[j][k]) ** 2 for k in range(3)) - 4.0) < 1e-6

    faces = [(i, j, k) for i in range(12) for j in range(i + 1, 12) for k in range(j + 1, 12)
             if near(i, j) and near(j, k) and near(i, k)]
    front = faces[0]
    c = tuple(sum(v[i][k] for i in front) / 3.0 for k in range(3))
    n = _unit(c)
    down = _unit(tuple(v[front[0]][k] - c[k] for k in range(3)))
    right = (down[1] * n[2] - down[2] * n[1], down[2] * n[0] - down[0] * n[2], down[0] * n[1] - down[1] * n[0])
    verts = [(_dot(p, right) / 2.0, _dot(p, down) / 2.0, _dot(p, n) / 2.0) for p in v]
    return verts, faces, 0


DIE_VERTS, DIE_FACES, DIE_FRONT = _build_die()


def _turn(p, yaw, pitch, roll):
    x, y, z = p
    c, s = math.cos(yaw), math.sin(yaw)
    x, z = x * c + z * s, -x * s + z * c
    c, s = math.cos(pitch), math.sin(pitch)
    y, z = y * c + z * s, -y * s + z * c
    c, s = math.cos(roll), math.sin(roll)
    x, y = x * c - y * s, x * s + y * c
    return x, y, z


def die_faces(side, yaw, pitch, roll, fog):
    """Видимые грани: [(это_передняя, [(x, y) x3], (r, g, b), свет)], от дальних к ближним.
    side — ребро в пикселях, fog 0..1 — насколько фигурка утонула в жидкости."""
    pts = [_turn(p, yaw, pitch, roll) for p in DIE_VERTS]
    front_z = DIE_VERTS[DIE_FACES[DIE_FRONT][0]][2] * side
    camera = side * 4.0
    light = _unit((-0.45, -0.65, 0.75))
    liquid = (62, 156, 36)
    out = []
    for index, face in enumerate(DIE_FACES):
        q = [tuple(pts[i][k] * side for k in range(3)) for i in face]
        c = tuple(sum(p[k] for p in q) / 3.0 for k in range(3))
        n = _unit(c)
        if _dot(n, (-c[0], -c[1], front_z + camera - c[2])) <= 0.0:
            continue                                   # грань отвернулась
        flat = [(p[0] * camera / (camera + front_z - p[2]), p[1] * camera / (camera + front_z - p[2])) for p in q]
        lit = max(0.0, _dot(n, light))
        depth = max(0.0, min(1.0, (front_z - c[2]) / (side * 0.45)))     # чем глубже, тем мутнее
        mix = max(0.0, min(1.0, 0.82 * depth + fog * 0.8))
        base = (10 + 40 * lit, 62 + 128 * lit, 34 + 62 * lit)
        if index == DIE_FRONT:
            base = (8 + 14 * lit, 52 + 58 * lit, 34 + 34 * lit)      # темнее, чтобы ответ читался
        color = tuple(int(base[k] * (1.0 - mix) + liquid[k] * mix) for k in range(3))
        out.append((c[2], index == DIE_FRONT, flat, color, lit * (1.0 - mix)))
    out.sort(key=lambda f: f[0])
    return [f[1:] for f in out]


# ------------------------------------------------------------------ объёмный корпус (считается по пикселям)
WINDOW = 0.56          # радиус окошка (доля радиуса шара)
COLLAR = 1.18          # внешний край оправы (доля радиуса окошка)


def _clamp(x):
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


def _smooth(a, b, x):
    t = _clamp((x - a) / (b - a))
    return t * t * (3.0 - 2.0 * t)


LIGHT = _unit((-0.5, -0.65, 0.58))                      # свет сверху слева (y смотрит вниз)
HALF = _unit((LIGHT[0], LIGHT[1], LIGHT[2] + 1.0))
SPOT = _unit((-0.50, -0.68, 0.54))                      # где на корпусе горит блик (выше оправы)
BOX_X = _unit((SPOT[2], 0.0, -SPOT[0]))                 # оси блика на поверхности
BOX_Y = (SPOT[1] * BOX_X[2] - SPOT[2] * BOX_X[1], SPOT[2] * BOX_X[0] - SPOT[0] * BOX_X[2],
         SPOT[0] * BOX_X[1] - SPOT[1] * BOX_X[0])


def shell_pixels(size):
    """RGBA корпуса size x size: глянцевая сфера с утопленной оправой окошка."""
    buf = bytearray(size * size * 4)
    half = size / 2.0
    outer = WINDOW * COLLAR
    for j in range(size):
        v = (j + 0.5 - half) / half
        for i in range(size):
            u = (i + 0.5 - half) / half
            r = math.sqrt(u * u + v * v)
            cover = _clamp((1.0 - r) * half + 0.5)       # сглаженный край
            if cover <= 0.0:
                continue
            z = math.sqrt(max(0.0, 1.0 - r * r))
            nx, ny, nz = u, v, z
            collar = r < outer
            if collar:                                   # скат оправы наклонён внутрь
                k = (r / WINDOW - 1.0) / (COLLAR - 1.0)  # 0 у стекла, 1 у корпуса
                tilt = 1.15 - 2.0 * _smooth(0.55, 1.0, k)
                q = r or 1.0
                nx, ny, nz = _unit((u - tilt * u / q, v - tilt * v / q, z))
            diff = max(0.0, nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2])
            spec = max(0.0, nx * HALF[0] + ny * HALF[1] + nz * HALF[2])
            ry = 2.0 * nz * ny                           # куда отражается взгляд (по вертикали)
            if collar:
                base = 14.0 + 105.0 * diff ** 1.5 + 190.0 * spec ** 24
                red, green, blue = base * 0.95, base * 0.98, base * 1.08
                shadow = 0.45 + 0.55 * _smooth(0.0, 0.18, k)
                red, green, blue = red * shadow, green * shadow, blue * shadow
            else:
                base = 3.0 + 62.0 * diff ** 2.2
                red, green, blue = base, base * 1.02, base * 1.16
                near = max(0.0, nx * SPOT[0] + ny * SPOT[1] + nz * SPOT[2])
                gloss = 60.0 * near ** 9 + 55.0 * near ** 60
                box = 0.0
                if near > 0.8:                                                 # отражение окна комнаты
                    bx = nx * BOX_X[0] + ny * BOX_X[1] + nz * BOX_X[2]
                    by = nx * BOX_Y[0] + ny * BOX_Y[1] + nz * BOX_Y[2] - 0.9 * bx * bx
                    box = ((1.0 - _smooth(0.19, 0.25, abs(bx))) * (1.0 - _smooth(0.065, 0.105, abs(by)))
                           * _smooth(0.008, 0.024, abs(bx)))
                floor = _smooth(0.15, 0.95, ry) * (1.0 - z) ** 0.6             # свет, отражённый от стола
                rim = (1.0 - z) ** 4
                red += gloss + 175.0 * box + 62.0 * floor + 40.0 * rim
                green += gloss + 182.0 * box + 68.0 * floor + 48.0 * rim
                blue += gloss + 198.0 * box + 92.0 * floor + 70.0 * rim
                groove = 0.35 + 0.65 * _smooth(outer, outer + 0.035, r)       # щель вокруг оправы
                red, green, blue = red * groove, green * groove, blue * groove
            o = (j * size + i) * 4
            buf[o] = min(255, int(red))
            buf[o + 1] = min(255, int(green))
            buf[o + 2] = min(255, int(blue))
            buf[o + 3] = int(255 * cover)
    return bytes(buf)


def glass_pixels(size):
    """RGBA стекла size x size: тень от оправы в глубине и блики на выпуклой линзе."""
    buf = bytearray(size * size * 4)
    half = size / 2.0
    for j in range(size):
        v = (j + 0.5 - half) / half
        for i in range(size):
            u = (i + 0.5 - half) / half
            r = math.sqrt(u * u + v * v)
            cover = _clamp((1.0 - r) * half + 0.5)
            if cover <= 0.0:
                continue
            # тень: край оправы заслоняет свет сверху слева
            dark = max(0.85 * _smooth(0.62, 1.12, math.hypot(u - 0.16, v - 0.2)), 0.8 * _smooth(0.78, 1.0, r))
            z = math.sqrt(max(0.0, 1.0 - 0.6 * r * r))
            nx, ny, nz = _unit((u * 0.775, v * 0.775, z))
            spec = max(0.0, nx * HALF[0] + ny * HALF[1] + nz * HALF[2])
            arc = (_smooth(0.62, 0.78, r) * (1.0 - _smooth(0.84, 0.95, r))
                   * _smooth(0.55, 0.98, -(u * 0.6 + v * 0.8) / (r or 1.0)))
            light = _clamp(0.85 * spec ** 90 + 0.34 * arc + 0.07 * spec ** 6)
            alpha = light + dark * (1.0 - light)
            if alpha <= 0.0:
                continue
            o = (j * size + i) * 4
            mix = light / alpha
            buf[o] = int(235 * mix)
            buf[o + 1] = int(248 * mix + 14 * (1.0 - mix))
            buf[o + 2] = int(255 * mix)
            buf[o + 3] = int(255 * alpha * cover)
    return bytes(buf)


def _to_image(data, size):
    return QImage(data, size, size, size * 4, QImage.Format.Format_RGBA8888).copy()


class Host(QObject):
    """Заменяет питомца: экран, настройки и звук."""
    _ActionSound = ActionSound
    _game_block = False
    coin = None

    def __init__(self):
        super().__init__()
        screen = QApplication.primaryScreen()
        area = screen.availableGeometry()
        self.screen_left = float(area.left())
        self.screen_right = float(area.left() + area.width())
        self.screen_top = float(area.top())
        self.screen_bottom = float(area.top() + area.height())
        self.dpr = screen.devicePixelRatio()
        self.cfg = {
            "body_height": 200,
            "ball_diameter": 1.3,     # размер шара: доля от body_height
            "sound_enabled": True,
            "sound_volume": 0.35,     # громкость: от 0 до 1
        }


class StandaloneBall(ParkourBall):
    def remove(self):
        super().remove()
        QApplication.quit()

    _layers = None
    _layers_key = None

    def _body_layers(self, R, rw):
        """Корпус и стекло считаются один раз и потом только выводятся."""
        dpr = max(1.0, min(2.0, float(self.devicePixelRatioF())))
        key = (min(520, int(round(2.0 * R * dpr))), min(360, int(round(2.0 * rw * dpr))))
        if self._layers_key != key:
            self._layers = (_to_image(shell_pixels(key[0]), key[0]), _to_image(glass_pixels(key[1]), key[1]))
            self._layers_key = key
        return self._layers

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        # почти невидимая заливка: иначе Windows пропускает клик сквозь прозрачные пиксели
        p.fillRect(self.rect(), QColor(0, 0, 0, 2))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(self.width() / 2.0, self.height() / 2.0)
        R = self.d / 2.0 * 0.93                                 # чуть меньше, чтобы внизу поместилась тень
        rw = R * WINDOW                                         # радиус окошка
        origin = QPointF(0.0, 0.0)
        p.setPen(Qt.PenStyle.NoPen)
        shell, glass = self._body_layers(R, rw)

        def radial(center, radius, stops):
            g = QRadialGradient(center, radius)
            for pos, rgba in stops:
                g.setColorAt(pos, QColor(*rgba))
            return QBrush(g)

        # --- тень под шаром
        p.save()
        p.translate(0.0, R * 0.97)
        p.scale(1.0, 0.13)
        p.setBrush(radial(origin, R * 0.9, ((0.0, (0, 0, 0, 170)), (0.55, (0, 0, 0, 95)), (1.0, (0, 0, 0, 0)))))
        p.drawEllipse(origin, R * 0.9, R * 0.9)
        p.restore()
        # --- сам шар
        p.drawImage(QRectF(-R, -R, 2.0 * R, 2.0 * R), shell)

        clip = QPainterPath()
        clip.addEllipse(origin, rw, rw)
        p.save()
        p.setClipPath(clip)
        # --- жидкость
        t, e = self._clock, self._energy
        sx, sy = self._sl[0] * rw, self._sl[1] * rw
        jig = min(1.6, 0.35 + 0.9 * e + 1.2 * math.hypot(self._sl[0], self._sl[1]))
        center = QPointF(0.2 * rw * math.cos(t * 0.5) + sx * 0.6, 0.2 * rw * math.sin(t * 0.4) + sy * 0.6)
        p.fillRect(QRectF(-rw, -rw, 2 * rw, 2 * rw),
                   radial(center, rw * 1.25, ((0.0, (175, 238, 72)), (0.45, (98, 198, 42)),
                                              (0.8, (42, 132, 30)), (1.0, (12, 55, 16)))))
        for i in range(6):                                      # густые комки
            bx = rw * 0.55 * math.sin(t * (0.35 + 0.11 * i) + i * 1.7) + sx * (0.5 + 0.1 * i)
            by = rw * 0.5 * math.cos(t * (0.29 + 0.09 * i) + i * 2.3) + sy * (0.5 + 0.1 * i)
            br = rw * (0.30 + 0.05 * (i % 3))
            wob = 1.0 + 0.18 * jig * math.sin(t * (2.2 + 0.7 * i) * (1.0 + 1.5 * e) + i)
            rgb, a = ((205, 255, 115), 160) if i % 2 == 0 else ((18, 92, 26), 150)
            p.setBrush(radial(QPointF(bx, by), br * 1.1, ((0.0, rgb + (a,)), (1.0, rgb + (0,)))))
            p.drawEllipse(QPointF(bx, by), br * wob, br / wob)

        self._paint_die(p, rw)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(215, 255, 150, 130))                  # пузырьки плывут перед фигуркой
        for b in self._bubbles:
            p.drawEllipse(QPointF(b[0] * rw, b[1] * rw), b[2] * rw, b[2] * rw)
        p.restore()
        p.drawImage(QRectF(-rw, -rw, 2.0 * rw, 2.0 * rw), glass)    # выпуклое стекло поверх всего
        p.end()

    def _paint_die(self, p, rw):
        alpha = max(0.0, min(1.0, self._tri_alpha))
        if alpha <= 0.01:
            return
        sunk = 1.0 - alpha                        # 1 — ушла в глубину, 0 — всплыла
        t = self._clock
        sx, sy = self._sl[0], self._sl[1]
        # плавает: слегка поворачивается и покачивается; при тряске кувыркается
        yaw = 0.17 * math.sin(t * 0.9) + 0.8 * sx + 2.4 * sunk
        pitch = 0.14 * math.sin(t * 0.7 + 1.0) + 0.8 * sy + 1.8 * sunk
        roll = math.radians(self._tri_rot) + 0.05 * math.sin(t * 0.55)
        side = rw * 1.08 * self._tri_scale
        x = sx * rw * 0.5 + 0.035 * rw * math.sin(t * 0.8)
        y = self._tri_dy * rw + sy * rw * 0.5 + 0.055 * rw * math.sin(t * 1.3)

        p.save()
        p.translate(x, y)
        p.setOpacity(alpha)
        shade = QRadialGradient(QPointF(0.12 * rw, 0.18 * rw), side * 0.95)      # тень в толще жидкости
        shade.setColorAt(0.35, QColor(0, 30, 0, 150))
        shade.setColorAt(1.0, QColor(0, 30, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(shade))
        p.drawEllipse(QPointF(0.12 * rw, 0.18 * rw), side * 0.95, side * 0.95)

        for is_front, pts, rgb, lit in die_faces(side, yaw, pitch, roll, sunk):
            poly = QPolygonF([QPointF(a, b) for a, b in pts])
            fill = QLinearGradient(poly.boundingRect().topLeft(), poly.boundingRect().bottomRight())
            base = QColor(*rgb)
            fill.setColorAt(0.0, base.lighter(128))
            fill.setColorAt(1.0, base.darker(125))
            p.setBrush(QBrush(fill))
            p.setPen(QPen(QColor(190, 255, 140, int(60 + 150 * lit)), max(0.8, rw * 0.018),
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolygon(poly)
            if is_front:
                self._paint_answer(p, pts, side)
        p.restore()

    def _paint_answer(self, p, pts, side):
        """Текст лежит прямо на передней грани и наклоняется вместе с ней."""
        flat = [_turn(DIE_VERTS[i], 0.0, 0.0, 0.0) for i in DIE_FACES[DIE_FRONT]]
        bottom = max(range(3), key=lambda i: flat[i][1])
        left, right = sorted((i for i in range(3) if i != bottom), key=lambda i: flat[i][0])
        tl, tr, b = pts[left], pts[right], pts[bottom]
        s = side * 2.0                            # раскладываем крупно и уменьшаем: буквы ровнее
        h = s * 0.8660254
        transform = QTransform((tr[0] - tl[0]) / s, (tr[1] - tl[1]) / s,
                               (b[0] - (tl[0] + tr[0]) / 2.0) / h, (b[1] - (tl[1] + tr[1]) / 2.0) / h,
                               (tl[0] + tr[0] + b[0]) / 3.0, (tl[1] + tr[1] + b[1]) / 3.0)
        p.save()
        p.setTransform(transform, True)
        font, lines, lh, top = self._text_layout(self._answer_key, s)
        p.setFont(font)
        for k, line in enumerate(lines):
            rect = QRectF(-s / 2.0, -h / 3.0 + top + k * lh, s, lh)
            p.setPen(QColor(0, 30, 0, 200))
            p.drawText(rect.translated(1.6, 1.6), Qt.AlignmentFlag.AlignCenter, line)
            p.setPen(QColor(236, 255, 214))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, line)
        p.restore()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    ball = StandaloneBall(Host())
    ball.spawn()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
