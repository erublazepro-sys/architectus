import math
import random
import time
from PyQt6.QtGui import QColor, QCursor, QImage, QPainter, QPixmap
from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from .config import (
    DANCE_STATES,
    DEBRIS_MAX_CUBES,
    DEBRIS_WHILE_DRAGGING,
    GLITCH_COLORS,
    GLITCH_EDGE_A,
    GLITCH_EDGE_B,
    LOOK_IDLE_MIN_GAP,
    POSE_GH,
    POSE_GW,
    POSE_ONESHOT_WINDOW,
    POSE_SKIP_PENALTY,
    POSE_W_ASPECT,
    POSE_W_VEL,
    SIT_STATE,
    STATE_SPEED,
    TRIP_MIN_GAP,
)
from .effects import GlitchDebris
from .transparency import PEREVOD_STATE, TRANSP_STATE
from .cards import _Cube
from .sprites import _pose_log


class PetAnimationMixin:
    def _stop_look(self):
        self.looking = False
        self.look_reason = None
        self.look_target = None

    def _align_switch(self, from_state, from_idx, to_state, to_idx):
        """При смене анимации сдвигает питомца так, чтобы фигура осталась
        на том же месте (центр фигуры в последнем кадре старой анимации =
        центр фигуры в первом кадре новой). Убирает "прыжок" при переходе."""
        if not (self._has_pool(from_state) and self._has_pool(to_state)):
            return
        d = self.direction
        off_from = self._frame_metric(from_state, "fx_off", from_idx)
        off_to = self._frame_metric(to_state, "fx_off", to_idx)
        fx = self._foot_x() - d * off_from + d * off_to
        if self.current_surface is not None:
            s_left, _, s_right, _ = self.current_surface
            margin = self.body_half_w + 2.0
            lo = max(self.screen_left, s_left) + margin
            hi = min(self.screen_right, s_right) - margin
            if hi > lo:
                fx = max(lo, min(hi, fx))
        self._set_foot_x(fx)
        self._apply_position()

    def _xf_times(self):
        """Длительности перехода: (растворение, глитч, всего, пауза до растворения).
        Растворение идёт в самой середине глитча — на пике помех, когда смену не видно."""
        dur = max(0.0, float(self.cfg.get("transition_xfade_ms", 220.0))) / 1000.0
        g = 0.0
        if self.cfg.get("transition_glitch", True):
            g = max(0.0, float(self.cfg.get("transition_glitch_ms", 360.0))) / 1000.0
        total = max(dur, g)
        return dur, g, total, (total - dur) / 2.0

    def _start_blend(self):
        """Запоминает, из какой анимации и с какого кадра идёт переход. Старая
        анимация не замирает: пока идёт переход она продолжает играть и
        растворяется в новую под глитчем (см. _xfade). Подбор кадра входа — в _match_entry."""
        old = self.current_state
        pix = self.label.pixmap()
        frozen = not self._has_pool(old)
        total = self._xf_times()[2]
        if self._xf is not None and self._xf["t"] < total:
            # прошлый переход ещё не закончился: замораживаем то, что сейчас на экране
            frozen = True
        if pix is None or pix.isNull():
            self._xf = None
            return
        self._xf = {
            "state": old,
            "idx": float(self.frame_idx.get(old, 0)),
            "dir": self.direction,
            "pix": pix,
            "frozen": frozen,
            "t": 0.0,
            "matched": False,
            "seed": random.randrange(1 << 30),
        }

    def _blend_pixmaps(self, old_pix, new_pix, t, dx=0.0):
        """Перекрёстное растворение: старый кадр гаснет (1-t), новый проступает (t).
        dx — на сколько логических px сдвинуть старый кадр, чтобы центры двух фигур
        совпали (иначе при растворении фигура двоится). Оба кадра на одном холсте."""
        if old_pix.size() != new_pix.size():
            return new_pix
        t = max(0.0, min(1.0, t))
        out = QPixmap(new_pix.size())
        out.setDevicePixelRatio(new_pix.devicePixelRatio())
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.setOpacity(1.0 - t)
        p.drawPixmap(QPointF(dx, 0.0), old_pix)
        p.setOpacity(t)
        p.drawPixmap(QPointF(0.0, 0.0), new_pix)
        p.end()
        return out

    def _glitch(self, pix, k, xf):
        """Фиолетовый голографический глитч поверх кадра. k: 0..1 — сила помех.
        Помехи обновляются рывками (примерно 20 раз в секунду), как сбой в картинке:
        полосы кадра сдвигаются в стороны, по краям цветные двойники, по фигуре
        бегают фиолетовые квадратики и линии развёртки, рядом мелькают пиксели."""
        if k <= 0.02:
            return pix
        step = int(xf["t"] / 0.05)
        rng = random.Random(xf["seed"] * 7919 + step)
        pal = xf.get("pal")
        if pal is None or xf.get("pal_step") != step:      # цвета берём с самой фигуры
            pal = xf["pal"] = self._figure_colors(pix, random.Random(xf["seed"] ^ step))
            xf["pal_step"] = step
        dpr = pix.devicePixelRatio() or 1.0
        w = pix.width() / dpr
        h = pix.height() / dpr
        base = pix.copy()

        def tinted(color):
            tp = pix.copy()
            q = QPainter(tp)
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            q.fillRect(QRectF(0, 0, w, h), QColor(color))
            q.end()
            return tp

        out = QPixmap(pix.size())
        out.setDevicePixelRatio(dpr)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)

        # тонкие цветные двойники по краям (RGB-сдвиг): видны только у контура,
        # сама фигура лежит поверх них целиком и не окрашивается
        off = 1.0 + 2.2 * k
        p.setOpacity(0.38 * k)
        p.drawPixmap(QPointF(-off, 0.0), tinted(GLITCH_EDGE_A))
        p.drawPixmap(QPointF(off, 0.0), tinted(GLITCH_EDGE_B))
        p.setOpacity(1.0)

        # сама фигура в родных цветах, нарезанная на полосы; часть полос сдвинута
        y = 0.0
        while y < h:
            bh = min(rng.uniform(4.0, 14.0), h - y)
            shift = 0.0
            if rng.random() < 0.06 + 0.34 * k:
                shift = rng.choice((-1.0, 1.0)) * rng.uniform(2.0, 9.0) * k
            p.drawPixmap(QRectF(shift, y, w, bh), base,
                         QRectF(0.0, y * dpr, float(pix.width()), bh * dpr))
            y += bh

        # блоки-смещения: прямоугольные куски самой фигуры сдвигаются в сторону
        # (цвета остаются родными — это "сбой" картинки, а не заливка)
        for _ in range(int(2 + 6 * k)):
            bw = rng.uniform(8.0, 26.0)
            bh = rng.uniform(4.0, 12.0)
            x0 = rng.uniform(0.0, max(1.0, w - bw))
            y0 = rng.uniform(0.0, max(1.0, h - bh))
            sh = rng.choice((-1.0, 1.0)) * rng.uniform(4.0, 14.0) * k
            p.drawPixmap(QRectF(x0 + sh, y0, bw, bh), base,
                         QRectF(x0 * dpr, y0 * dpr, bw * dpr, bh * dpr))

        # едва заметные линии развёртки по фигуре
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        line = QColor("#c9a6ff")
        line.setAlpha(int(26 * k))
        yy = float(step % 4)
        while yy < h:
            p.fillRect(QRectF(0, yy, w, 1.0), line)
            yy += 4.0
        # пара еле видимых световых квадратиков на самой фигуре
        for _ in range(int(2 + 4 * k)):
            s = rng.choice((4, 6, 8))
            c = QColor(rng.choice(pal))
            c.setAlphaF(rng.uniform(0.10, 0.22))
            p.fillRect(QRectF(rng.uniform(0, max(1.0, w - s)), rng.uniform(0, max(1.0, h - s)), s, s), c)

        # яркие мелкие квадратики вокруг фигуры — основной "голографический" акцент
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        for _ in range(0 if xf.get("shed") else int(3 + 9 * k)):   # после срыва кубики уже сыпятся
            s = rng.choice((3, 4, 5, 7))
            c = QColor(rng.choice(pal))
            c.setAlphaF(rng.uniform(0.35, 0.85))
            x = min(max(0.0, w / 2.0 + rng.gauss(0.0, w * 0.24)), w - s)
            yq = rng.uniform(h * 0.12, h - s)
            p.fillRect(QRectF(x, yq, s, s), c)
        p.end()
        return out

    @staticmethod
    def _figure_colors(pix, rng, n=16):
        """Несколько цветов с самой фигуры (для кубиков глитча). Нет фигуры — цвета глитча."""
        dpr = pix.devicePixelRatio() or 1.0
        img = pix.toImage()
        w, h = pix.width() / dpr, pix.height() / dpr
        out = []
        for _ in range(n * 8):
            c = img.pixelColor(int(rng.uniform(0.0, w) * dpr), int(rng.uniform(0.0, h) * dpr))
            if c.alpha() > 60:
                c.setAlpha(255)
                out.append(c.name())
                if len(out) >= n:
                    break
        return out or list(GLITCH_COLORS)

    def _shed_cubes(self, pix, xf):
        """Конец перехода: силуэт питомца в этот момент превращается в мозаику из кубиков
        (каждый — цвета своего пикселя, вместе они повторяют фигуру один в один) и тут же
        рассыпается как физические частицы (см. GlitchDebris)."""
        dpr = pix.devicePixelRatio() or 1.0
        w = pix.width() / dpr
        h = pix.height() / dpr
        img = pix.toImage().convertToFormat(QImage.Format.Format_ARGB32)
        rng = random.Random(xf["seed"] ^ 0x5BD1)
        iw, ih = img.width(), img.height()

        def px_at(x, y):
            return img.pixel(min(iw - 1, max(0, int(x * dpr))), min(ih - 1, max(0, int(y * dpr))))

        # размер как в первой версии (около 3–9 px под размер питомца): мелкие плитки 4*sk,
        # и часть из них склеена по 2x2 в крупные — тот же разнобой размеров, но силуэт без дыр
        sk = min(1.6, max(0.8, h / 180.0))
        base = max(3, int(round(4.0 * sk)))
        while True:
            grid = {}
            for gy in range(int(math.ceil(h / base))):
                for gx in range(int(math.ceil(w / base))):
                    v = px_at((gx + 0.5) * base, (gy + 0.5) * base)
                    if (v >> 24) > 60:
                        grid[(gx, gy)] = ((v >> 16) & 255, (v >> 8) & 255, v & 255)
            if len(grid) <= DEBRIS_MAX_CUBES or base >= 12:
                break
            base += 1
        if not grid:
            return
        tiles, used = [], set()
        for (gx, gy), col in grid.items():
            if (gx, gy) in used:
                continue
            if gx % 2 == 0 and gy % 2 == 0 and rng.random() < 0.22:
                quad = [(gx, gy), (gx + 1, gy), (gx, gy + 1), (gx + 1, gy + 1)]
                if all(q in grid and q not in used for q in quad):
                    r = sum(grid[q][0] for q in quad) // 4
                    g_ = sum(grid[q][1] for q in quad) // 4
                    b_ = sum(grid[q][2] for q in quad) // 4
                    used.update(quad)
                    tiles.append(((gx + 1) * base, (gy + 1) * base, "#%02x%02x%02x" % (r, g_, b_), 2.0 * base))
                    continue
            used.add((gx, gy))
            tiles.append(((gx + 0.5) * base, (gy + 0.5) * base, "#%02x%02x%02x" % col, float(base)))
        inherit = float(self.vx) * 0.5 if (self.falling or self.jumping) else 0.0
        ox, oy = float(round(self.x)), float(round(self.y))
        cubes = []
        for cx, cy, col, size in tiles:
            dx = (cx - w / 2.0) / max(1.0, w / 2.0)
            vx = dx * rng.uniform(120.0, 320.0) + rng.gauss(0.0, 40.0) + inherit
            vy = -rng.uniform(20.0, 260.0) * (1.0 - 0.4 * cy / max(1.0, h))
            # силуэт стоит долю секунды и крошится волной сверху вниз с шумом
            delay = 0.02 + 0.09 * cy / max(1.0, h) + rng.uniform(0.0, 0.07)
            cubes.append(_Cube(ox + cx, oy + cy, vx, vy, size, col, delay=delay, tile=True))
        floors = [(float(sl), float(sy), float(sr))
                  for sl, sy, sr, _k in self._get_surfaces(0.5)]
        mx = ox + w / 2.0
        left = int(max(self.screen_left, mx - 420.0))
        right = int(min(self.screen_right, mx + 420.0))
        top = int(max(self.screen_top, oy - 80.0))
        bottom = int(min(self.screen_bottom, self.ground_y + 8.0))
        deb = getattr(self, "_debris", None)
        if deb is None:
            deb = self._debris = GlitchDebris()
        deb.burst(cubes, floors, QRect(left, top, max(40, right - left), max(40, bottom - top)),
                  follow=lambda: (float(self.x), float(self.y)))

    def _xfade(self, pix, state, idx, dt):
        """Накладывает на текущий кадр уходящую старую анимацию и глитч (если идёт переход)."""
        xf = self._xf
        if xf is None:
            return pix
        dur, g, total, off = self._xf_times()
        if total <= 0 or xf["t"] >= total:
            self._xf = None
            return pix
        t_now = xf["t"]
        if dur > 0:
            tb = max(0.0, min(1.0, (t_now - off) / dur))
        else:
            tb = 1.0 if t_now >= off else 0.0
        tb = tb * tb * (3.0 - 2.0 * tb)   # плавный разгон и торможение
        old_pix = xf["pix"]
        dx = 0.0
        ost = xf["state"]
        if not xf["frozen"]:
            frames_o, mirrored_o = self.sprites.get(ost, ([], []))
            n_o = len(frames_o)
            if n_o:
                fps = max(1.0, float(self.cfg["anim_fps"])) * STATE_SPEED.get(ost, 1.0)
                xf["idx"] += dt * fps
                if ost in ("walk", "hang", "fall", "climb", "hook", "miska_stop", "idle", SIT_STATE, TRANSP_STATE, PEREVOD_STATE):
                    oi = int(xf["idx"]) % n_o
                else:
                    oi = min(int(xf["idx"]), n_o - 1)   # разовая анимация: держит последний кадр
                old_pix = (mirrored_o if xf["dir"] == 1 else frames_o)[oi]
                dx = (xf["dir"] * self._frame_metric(ost, "fx_off", oi)
                      - self.direction * self._frame_metric(state, "fx_off", idx))
        xf["t"] += dt
        # новая анимация полностью проявилась -> кубики глитча осыпаются на пол
        if (g > 0 and tb >= 1.0 and not xf.get("shed")
                and (DEBRIS_WHILE_DRAGGING or not self.dragging)
                and self.cfg.get("transition_glitch_debris", True)):
            xf["shed"] = True
            try:
                self._shed_cubes(pix, xf)
            except Exception:  # noqa: BLE001
                import traceback
                _pose_log("ОШИБКА в _shed_cubes:\n" + traceback.format_exc())
        out = pix if tb >= 1.0 else self._blend_pixmaps(old_pix, pix, tb, dx)
        if g > 0 and t_now < g:
            u = t_now / g
            out = self._glitch(out, math.sin(math.pi * u) ** 0.8, xf)
        return out

    # ---------------------------------------------- подбор позы (Motion Matching)
    @staticmethod
    def _flip_desc(vec):
        """Отражает силуэт по горизонтали (если питомец успел развернуться)."""
        out = []
        for y in range(POSE_GH):
            row = vec[y * POSE_GW:(y + 1) * POSE_GW]
            out.extend(reversed(row))
        return out

    def _pose_transition_ok(self, old: str, new: str) -> bool:
        """Подбор позы включается только там, где питомец спокойно стоит на
        поверхности. Падения, прыжки, лазание, подвес на курсоре двигаются
        по своей физике — их позицию не трогаем."""
        src = (old in ("walk", "trip", "udivlenie", "look", "hook", "standup", "miska_stop", "idle")
               or old in DANCE_STATES or old in (TRANSP_STATE, PEREVOD_STATE, SIT_STATE))
        dst = (new in ("walk", "trip", "udivlenie", "idle")
               or (new == "look" and self.look_reason == "idle")
               or new in DANCE_STATES or new in (TRANSP_STATE, PEREVOD_STATE, SIT_STATE))
        return src and dst and old != new

    def _best_entry(self, old: str, old_idx: int, old_dir: int, new: str):
        """Кадр новой анимации, больше всего похожий на текущую позу (силуэт +
        направление движения + пропорции). None — если подобрать нечем."""
        po, pn = self.pools.get(old), self.pools.get(new)
        if not po or not pn:
            return None
        do, vo, ao = po.get("desc"), po.get("vel"), po.get("asp")
        dn, vn, an = pn.get("desc"), pn.get("vel"), pn.get("asp")
        if not (do and vo and ao and dn and vn and an):
            return None
        i = max(0, min(int(old_idx), len(do) - 1))
        pose, vel, asp = do[i], vo[i], ao[i]
        if old_dir != self.direction:
            pose, vel = self._flip_desc(pose), self._flip_desc(vel)
        n = len(dn)
        looped = new in ("walk", "idle", TRANSP_STATE, SIT_STATE)
        cand = range(n) if looped else range(max(1, int(n * POSE_ONESHOT_WINDOW)))
        k = float(len(pose))
        best_j, best_c = 0, float("inf")
        for j in cand:
            pj, vj = dn[j], vn[j]
            c = sum((a - b) ** 2 for a, b in zip(pose, pj))
            c += POSE_W_VEL * sum((a - b) ** 2 for a, b in zip(vel, vj))
            c = c / k + POSE_W_ASPECT * (asp - an[j]) ** 2
            if not looped:
                c += POSE_SKIP_PENALTY * j / n
            if c < best_c:
                best_c, best_j = c, j
        return best_j

    def _match_entry(self, new_state: str):
        """Вызывается один раз сразу после смены анимации: переставляет начало
        новой анимации на самый похожий кадр и сдвигает питомца, чтобы фигура не
        прыгнула. Заодно ходьба после остановки разгоняется плавно."""
        xf = self._xf
        if xf is None or not self.cfg.get("pose_match", True):
            _pose_log(f"переход -> {new_state}: подбор выключен или нет данных о переходе")
            return
        old = xf["state"]
        if not self._pose_transition_ok(old, new_state):
            _pose_log(f"{old} -> {new_state}: подбор не применяется для этой пары")
            return
        j = self._best_entry(old, int(xf["idx"]), xf["dir"], new_state)
        cur = self.frame_idx.get(new_state, 0)
        _pose_log(f"{old} (кадр {int(xf['idx'])}) -> {new_state}: вход был бы с {cur}, "
                  f"подобран кадр {j}, растворение {self.cfg.get('transition_xfade_ms')} мс")
        if j is not None and j != cur:
            self._align_switch(new_state, cur, new_state, j)
            self.frame_idx[new_state] = j
        if new_state == "walk":
            ws = self._walk_speed()
            f0 = (self._speed_cur / ws) if ws > 1e-6 else 1.0
            f0 = max(0.0, min(3.0, f0))
            self._ramp_f0 = f0
            self._walk_ramp = 0.0 if abs(f0 - 1.0) > 0.05 else 1.0

    def _maybe_start_trip(self, dt: float):
        """Изредка, случайно, ни с того ни с сего — споткнуться."""
        interval = float(self.cfg.get("trip_interval", 60.0))
        if interval <= 0 or not self._has_pool("trip"):
            return
        if time.monotonic() - self.last_trip_time < TRIP_MIN_GAP:
            return
        if random.random() < dt / interval:
            self._align_switch("walk", self.frame_idx["walk"], "trip", 0)
            self.tripping = True
            self.last_trip_time = time.monotonic()
            self.frame_idx["trip"] = 0
            self.anim_accum = 0.0

    def _maybe_start_idle_look(self, dt: float):
        """Изредка, случайно — остановиться и осмотреться (со случайным звуком из misli)."""
        interval = float(self.cfg.get("look_idle_interval", 40.0))
        st = "udivlenie" if self._has_pool("udivlenie") else "look"
        if interval <= 0 or not self._has_pool(st):
            return
        if time.monotonic() - self.last_idle_look_time < LOOK_IDLE_MIN_GAP:
            return
        if random.random() < dt / interval:
            self._align_switch("walk", self.frame_idx["walk"], st, 0)
            self.looking = True
            self.look_count = 0
            self.look_reason = "idle"
            self.look_target = None
            self.last_idle_look_time = time.monotonic()
            self.frame_idx["look"] = 0
            self.frame_idx["udivlenie"] = 0
            self.anim_accum = 0.0

    # ------------------------------------ мышка на питомце -> остановился, стоит в позе
    def _mouse_over_pet(self, margin: float = 0.0) -> bool:
        """Мышка над фигурой питомца? Прямоугольник вокруг фигуры (по росту и ширине ходьбы)
        плюс запас margin px — чтобы на границе не дёргалось туда-сюда."""
        cp = QCursor.pos()
        st = self.current_state
        cx = self._foot_x() - self.direction * self._frame_metric(st, "fx_off", self.frame_idx.get(st, 0))
        half = self.body_half_w * 1.25 + margin
        feet = self._feet_y()
        top = feet - float(self.cfg["body_height"]) - margin
        return cx - half <= cp.x() <= cx + half and top <= cp.y() <= feet + margin

    def _mouse_stop_allowed(self) -> bool:
        """Останавливаться по мышке можно, только пока он просто ходит (не в режиме прозрачности
        или переводчика, не спотыкается, не осматривается, не падает, не лезет, не у меню)."""
        return (self.has_frames and self._has_pool("miska_stop")
                and not (self.dragging or self.falling or self.jumping or self.climbing
                         or self.standing_up or self.looking or self.tripping or self.trim_open
                         or self.dancing or self.transparency or self.translating or self.menu_open))

    def _update_mouse_stop(self):
        if not self._mouse_stop_allowed():
            if self.mouse_hover_stop:
                self._end_mouse_stop()
            return
        over = self._mouse_over_pet(24.0 if self.mouse_hover_stop else 0.0)
        if over and not self.mouse_hover_stop:
            self._begin_mouse_stop()
        elif not over and self.mouse_hover_stop:
            self._end_mouse_stop()

    def _begin_mouse_stop(self):
        st = self.current_state
        self._align_switch(st, self.frame_idx.get(st, 0), "miska_stop", 0)
        self.frame_idx["miska_stop"] = 0
        self.anim_accum = 0.0
        self.mouse_hover_stop = True

    def _end_mouse_stop(self):
        was = self.mouse_hover_stop
        self.mouse_hover_stop = False
        if not was:
            return
        if (self.current_state == "miska_stop"
                and not (self.transparency or self.translating or self.dragging or self.falling
                         or self.jumping or self.climbing)):
            self._align_switch("miska_stop", self.frame_idx["miska_stop"], "walk", 0)
            self.frame_idx["walk"] = 0
            self.anim_accum = 0.0

    def _trip_speed(self) -> float:
        """Скорость во время спотыкания — ровно такая, как в самой анимации.

        Раньше, если в кадрах не было заметного сдвига, питомец ехал с
        половиной скорости ходьбы — а ноги в анимации этого не делали,
        поэтому фигура "уезжала". Теперь:
          * путь, который убрала камера Blender, берём из anim_info.json;
          * путь, который остался в самих кадрах (если большой), — из кадров;
          * если ни того, ни другого нет — стоит на месте (анимация сама
            всё показывает, ничего не скользит).
        """
        pool = self.pools.get("trip")
        if pool is None:
            return 0.0
        fps = max(1.0, float(self.cfg["anim_fps"])) * STATE_SPEED.get("trip", 1.0)
        n = pool["n"]
        px_per_frame = 0.0
        if abs(pool["drift_per_frame"]) * n > 0.3 * pool["ref"]:
            px_per_frame += abs(pool["drift_per_frame"])
        info = pool.get("info") or {}
        if info.get("root_motion"):
            # travel_per_frame — в долях роста персонажа в Blender; рост в
            # пикселях кадра — средняя высота фигуры в этой же анимации
            px_per_frame += float(info.get("travel_per_frame", 0.0)) * pool["median_h"]
        return px_per_frame * self.trip_scale * fps

    def _walk_speed(self) -> float:
        """Скорость ходьбы, согласованная с анимацией (без пробуксовки).

        За один цикл анимации ходьбы тело должно пройти ровно длину цикла
        (два шага). Поэтому скорость = длина цикла × циклов в секунду.
        """
        pool = self.pools.get("walk")
        if not self.has_frames or pool is None:
            return 80.0
        fps = max(1.0, float(self.cfg["anim_fps"]))
        n = pool["n"]
        drift = abs(pool["drift_per_frame"]) * n
        if drift > 0.3 * pool["ref"]:
            # В кадрах есть root motion: берём реальную длину шага из анимации
            return abs(pool["drift_per_frame"]) * self.walk_scale * fps * float(self.cfg["stride"]) / 0.85
        cycle_px = float(self.cfg["stride"]) * pool["ref"] * self.walk_scale
        return cycle_px * fps / n

    def tick(self):
        now = time.perf_counter()
        dt = min(0.05, max(0.0, now - self.last_time))
        self.last_time = now
        if self._game_block and not self._sit_mode:
            return   # идёт игра на этом мониторе: питомец спрятан и стоит на паузе

        if self.dragging:
            # Отпускание кнопки могло не дойти до питомца (его перехватило меню, всплывшее
            # окошко, диалог Windows, Alt+Tab...). Тогда он висел «в руке», хотя мышь уже
            # отпущена. Теперь каждый кадр спрашиваем у системы, держишь ли ты его.
            if not self._left_button_down():
                self._drag_lost += 1
                if self._drag_lost >= 2:          # два кадра подряд — точно отпущено
                    self._drag_lost = 0
                    self._end_drag()
            else:
                self._drag_lost = 0
                # и следуем за курсором, даже если события движения мыши где-то потерялись
                cp = QCursor.pos()
                nx, ny = cp.x() - self.drag_offset.x(), cp.y() - self.drag_offset.y()
                if abs(nx - self.x) > 0.5 or abs(ny - self.y) > 0.5:
                    self.x, self.y = nx, ny
                    self._apply_position()

        if not self.dragging:
            if self.falling:
                self._tick_fall(dt)
            elif self.jumping:
                self._tick_jump(dt)
            elif self.climbing:
                if self.climb_over is not None:
                    self._tick_climb_over(dt)
                else:
                    self._tick_climb(dt)
            elif self.current_surface is None:
                self._start_fall(0.0)
            else:
                self._tick_ground(dt)
            self._apply_position()

        self._update_visuals(dt)
        self._rope_update(dt)
        self._update_bag(dt)
        if self.bubble.isVisible():
            self._place_bubble()
        if self.timer_bubble.isVisible():
            self._place_timer_bubble()
        if self.alert_bubble.isVisible():
            self._place_alert_bubble()
        if self.dl_bubble.isVisible():
            self._place_dl_bubble()
        if self.song_bubble.isVisible():
            self._place_song_bubble()
        if self.fix_bubble.isVisible():
            self._place_fix_bubble()
        if self.trim_panel.isVisible():
            self._place_trim_panel()
        if self.sketch_panel.isVisible():
            self._place_sketch_panel()
        if self.mode_picker.isVisible():
            self._place_mode_picker()
        if self.translate_win.isVisible():
            self._place_translate_window()
        self._update_mic_label()
        if self.weather_overlay.isVisible():
            self._place_weather()
