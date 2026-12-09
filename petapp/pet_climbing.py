import math
import random
from .effects import ClimbRope
from .config import ROPE_HAND_DX, ROPE_HAND_DY, STATE_SPEED


class PetClimbingMixin:
    def _find_wall_ahead(self, fx: float, margin: float):
        """Ближайшая боковая стенка окна по ходу движения, по которой МОЖНО лезть.

        Стенка — край окна, которое стоит "на том же полу", что и питомец:
        его низ доходит почти до уровня ног, а верх выше головы.
        Кроме того, стенка должна быть НАСТОЯЩЕЙ, то есть:
          * её видно: край окна не закрыт другими окнами, которые лежат выше
            (иначе он лез бы по "воздуху" вдоль окна, спрятанного за другим);
          * наверху есть куда встать: верх окна не закрыт другими окнами.
        """
        if not self.cfg.get("look_at_walls", True):
            return None
        feet = self._feet_y()
        body_h = float(self.cfg["body_height"])
        own = self.current_surface[3] if self.current_surface else None
        windows = list(self._windows)
        candidates = []
        for idx, (L, T, R, B, hwnd) in enumerate(windows):
            if hwnd == own:
                continue
            if not (T <= feet - body_h * 0.8 and B >= feet - 40):
                continue
            if self.direction > 0:
                wx = L
                if wx <= fx + 1.0 or wx >= self.screen_right - 2:
                    continue
                dist = wx - fx
            else:
                wx = R
                if wx >= fx - 1.0 or wx <= self.screen_left + 2:
                    continue
                dist = fx - wx
            if dist < margin * 0.5:
                continue  # уже "внутри" стенки (окно появилось поверх него)
            candidates.append((dist, wx, idx, (L, T, R, B), hwnd))
        candidates.sort(key=lambda c: c[0])
        for dist, wx, idx, win, hwnd in candidates:
            if not self._wall_is_visible(windows, idx, wx, win[1], feet):
                continue
            if not self._top_free_for_climb(win, hwnd):
                continue
            return wx, hwnd
        return None

    def _wall_is_visible(self, windows, index, wx, y_top, y_bottom):
        """Виден ли край окна windows[index] на всей высоте от пола до верха окна
        (не закрыт ли он окнами выше по Z — они стоят в списке раньше)."""
        x = wx + 3.0 * self.direction       # точка чуть внутри окна у самого края
        y_top = max(y_top, self.screen_top)
        total = 0
        visible = 0
        y = y_bottom - 4.0
        while True:
            total += 1
            covered = False
            for L, T, R, B, _h in windows[:index]:
                if L <= x <= R and T <= y <= B:
                    covered = True
                    break
            if not covered:
                visible += 1
            if y <= y_top:
                break
            y = max(y_top, y - 30.0)
        return total > 0 and visible / total >= 0.85

    def _top_free_for_climb(self, win, hwnd):
        """Есть ли наверху окна место, куда он встанет после лазания."""
        tx = self._top_spot(win)
        for sl, _st, sr, key in self._get_surfaces(0.4):
            if key == hwnd and sl - 2.0 <= tx <= sr + 2.0:
                return True
        # верх окна почти у края экрана: встать там негде, но долезть до верха можно —
        # наверху он сорвётся и упадёт (см. _start_climb_over / _finish_climb)
        T = win[1]
        if self.screen_top <= T < self.screen_top + float(self.cfg["body_height"]) * 0.9:
            return True
        return False

    def _on_edge(self, reason: str, target):
        """Дошёл до края.

        Оглядывается ТОЛЬКО перед тем, как полезть по стенке окна вверх.
          * стенка окна: решаем, полезет ли он (climb_chance). Если да —
            сначала оглядывается, потом лезет. Если нет — просто разворот.
          * край окна, по верху которого идёт: иногда спрыгивает
            (jump_chance), иначе просто разворачивается.
          * край экрана: просто разворот.
        """
        self.tripping = False

        if reason == "cliff":
            if (
                target is not None
                and self._has_pool("down")
                and random.random() < float(self.cfg.get("jump_chance", 0.3))
            ):
                self._start_jump(target)
                return
            self.direction = -self.direction
            return

        if (
            reason == "wall"
            and target is not None
            and self._has_pool("climb")
            and random.random() < float(self.cfg.get("climb_chance", 1.0))
        ):
            if self._has_pool("look") and self.cfg.get("look_at_walls", True):
                # оглядывается перед подъёмом, потом лезет (_finish_look)
                self.looking = True
                self.look_count = 0
                self.look_reason = "wall"
                self.look_target = target
                self.frame_idx["look"] = 0
                self.anim_accum = 0.0
                self._rope_spawn(target)   # пока оглядывается, сверху сбрасывают верёвку
            else:
                self._start_climb(target)
            return

        self.direction = -self.direction

    def _finish_look(self):
        """Оглядывание закончилось: лезет по стенке (решение уже принято)."""
        reason, target = self.look_reason, self.look_target
        if reason == "idle":
            # обычный осмотр посреди ходьбы: просто идёт дальше, не разворачиваясь
            st = "udivlenie" if self._has_pool("udivlenie") else "look"
            self._align_switch(st, self.frame_idx[st], "walk", 0)
            self._stop_look()
            self.frame_idx["walk"] = 0
            self.anim_accum = 0.0
            return
        self._stop_look()
        self.frame_idx["walk"] = 0
        if reason == "wall" and target is not None and self._has_pool("climb"):
            self._align_switch("look", self.frame_idx["look"], "climb", 0)
            self._start_climb(target)
            return
        self.direction = -self.direction

    def _start_climb(self, hwnd):
        self.climbing = True
        self.climb_target = hwnd
        self.climb_rect = None
        self.climb_over = None
        self.current_surface = None
        self.vy = 0.0
        self.frame_idx["climb"] = 0
        self.anim_accum = 0.0
        self._rope_spawn(hwnd)

    # ------------------------------------------------------- верёвка для лазания
    def _rope_hand(self):
        """Где сейчас руки питомца (x, y в логических px): в эту точку верёвка вставляется в руки.
        Берётся из кадров анимации «climb» (где у кадра руки), между кадрами плавно."""
        st = "climb"
        pool = self.pools.get(st) or {}
        offs = pool.get("hand_off") or []
        ups = pool.get("hand_up") or []
        d = self.direction
        fx = self._foot_x()
        feet = self._feet_y()
        n = len(offs)
        if n == 0 or len(ups) != n:
            idx = self.frame_idx.get(st, 0)
            return (fx + d * self.climb_wall_dist, feet - self._frame_metric(st, "top", idx))
        i = self.frame_idx.get(st, 0) % n
        j = (i + 1) % n
        frame_dur = 1.0 / (max(1.0, float(self.cfg["anim_fps"])) * STATE_SPEED.get(st, 1.0))
        k = max(0.0, min(1.0, self.anim_accum / frame_dur)) if self.current_state == st else 0.0
        off = offs[i] + (offs[j] - offs[i]) * k
        up = ups[i] + (ups[j] - ups[i]) * k
        return (fx - d * off + d * ROPE_HAND_DX, feet - up + ROPE_HAND_DY)

    def _rope_spawn(self, hwnd):
        """Сверху стенки окна сбрасывают верёвку: она разворачивается вниз и ровно повисает."""
        if not self._has_pool("climb"):
            return
        rope = self.rope
        if rope is not None and rope.active and rope.mode in ("drop", "hang"):
            return
        self._get_surfaces(0.1)
        win = self._find_window(hwnd)
        if win is None:
            return
        L, T, R, B = win
        d = self.direction
        wall_x = L if d > 0 else R
        body = float(self.cfg["body_height"])
        floor_y = self._feet_y()
        length = max(80.0, (floor_y - T) + 0.4 * body)   # до пола и ещё хвост, который ляжет на пол
        if rope is None:
            rope = self.rope = ClimbRope(self)
        rope.start(wall_x - d * 6.0, T, length, floor_y, max(3.2, min(7.5, body * 0.04)))

    def _rope_update(self, dt):
        rope = self.rope
        if rope is None or not rope.active:
            return
        if self._game_block:
            rope.stop()
            return
        grip = None
        if self.climbing and self.climb_over is None and self.current_state == "climb":
            grip = self._rope_hand()
        elif (self.climbing and self.climb_over is not None) or not (
                self.climbing or (self.looking and self.look_reason == "wall")):
            rope.release()      # залез наверх или передумал / сорвался — верёвка отпущена
        rope.step(dt, grip)

    def _stop_climb(self):
        self.climbing = False
        self.climb_target = None
        self.climb_rect = None
        self.climb_over = None

    def _climb_speed(self) -> float:
        """Скорость подъёма, px/с (растёт вместе со скоростью анимации)."""
        fps = max(1.0, float(self.cfg["anim_fps"]))
        return float(self.cfg["climb_speed"]) * float(self.cfg["body_height"]) * fps / 24.0

    def _climb_window_ok(self):
        """Окно, по которому лезет, на месте? Возвращает его прямоугольник или None.

        Если окно закрыли, свернули, сдвинули или изменили размер — None
        (тогда питомец падает, а не летает за окном).
        """
        self._get_surfaces(0.1)  # заодно обновляет список окон self._windows
        win = self._find_window(self.climb_target)
        if win is None:
            return None
        if self.climb_rect is None:
            self.climb_rect = win
        elif any(abs(a - b) > 3.0 for a, b in zip(win, self.climb_rect)):
            return None
        return win

    def _tick_climb(self, dt):
        win = self._climb_window_ok()
        if win is None:
            self._start_fall(0.0)
            return
        L, T, R, B = win

        # Горизонталь: прижимаемся к стенке (плавно подъезжаем, без скачка)
        gap = float(self.cfg.get("climb_wall_gap", 0))
        if self.direction > 0:
            target_fx = L - self.climb_wall_dist - gap
        else:
            target_fx = R + self.climb_wall_dist + gap
        fx = self._foot_x()
        diff = target_fx - fx
        max_step = 150.0 * dt
        if abs(diff) <= max_step:
            fx = target_fx
        else:
            fx += math.copysign(max_step, diff)
        self._set_foot_x(fx)

        # Вертикаль: поднимаемся до верха окна
        new_feet = self._feet_y() - self._climb_speed() * dt

        if self._has_pool("climbing"):
            # Есть анимация залезания: включаем её, как только РУКИ
            # (верх фигуры в текущем кадре лазания) дошли до верха окна
            hands_y = new_feet - self._frame_metric("climb", "top", self.frame_idx["climb"])
            if hands_y <= T:
                self.y = self._top_from_feet(new_feet)
                self._start_climb_over(win)
                return
        elif new_feet <= T:
            self._finish_climb(win)
            return
        self.y = self._top_from_feet(new_feet)

    def _top_spot(self, win):
        """Где питомец встанет на верх окна после лазания (x ног)."""
        L, T, R, B = win
        margin = self.body_half_w + 2.0
        return L + margin if self.direction > 0 else R - margin

    def _top_is_free(self, hwnd, fx):
        """Есть ли на верху окна hwnd место в точке fx (не закрыто другими окнами)."""
        self._surfaces = None
        for s in self._get_surfaces(0.0):
            if s[3] == hwnd and s[0] - 2.0 <= fx <= s[2] + 2.0:
                return s
        return None

    def _start_climb_over(self, win):
        """Руки дошли до верха окна: включаем анимацию залезания.

        Питомец плавно переезжает из точки, где он висит на стенке, в точку,
        где стоит на верху окна. Начало и конец подобраны по самим кадрам,
        чтобы при смене анимаций не было скачков.
        """
        L, T, R, B = win
        hwnd = self.climb_target
        wfx = self._top_spot(win)
        if self._top_is_free(hwnd, wfx) is None:
            # наверху некуда встать (закрыто окнами или край экрана) — срывается и падает,
            # а внизу идёт в другую сторону, чтобы не лезть сюда же снова
            self._start_fall(0.0)
            self.direction = -self.direction
            return

        d = self.direction
        cur_fx = self._foot_x()
        cur_feet = self._feet_y()
        ci = self.frame_idx["climb"]

        # Начало: руки первого кадра залезания — на верхнем крае окна,
        # центр фигуры там же, где был при лазании
        top0 = self._frame_metric("climbing", "top", 0)
        off0 = self._frame_metric("climbing", "fx_off", 0)
        off_climb = self._frame_metric("climb", "fx_off", ci)
        start_feet = min(T + top0, cur_feet)
        start_fx = cur_fx - d * off_climb + d * off0

        # Конец: ноги последнего кадра — на верхнем крае окна, центр фигуры —
        # там, где потом начнёт ходить
        lift_n = self._frame_metric("climbing", "lift", -1)
        off_n = self._frame_metric("climbing", "fx_off", -1)
        end_feet = T + lift_n
        end_fx = wfx + d * off_n

        self.climb_over = {
            "hwnd": hwnd,
            "T": T,
            "walk_fx": wfx,
            "start": (start_fx, start_feet),
            "end": (end_fx, end_feet),
        }
        self.frame_idx["climbing"] = 0
        self.anim_accum = 0.0
        self._set_foot_x(start_fx)
        self.y = self._top_from_feet(start_feet)

    def _tick_climb_over(self, dt):
        """Во время залезания плавно двигаем питомца от стенки на верх окна."""
        win = self._climb_window_ok()
        if win is None:
            self._start_fall(0.0)
            return
        frames = self.sprites.get("climbing", ([], []))[0]
        n = len(frames)
        if n <= 1:
            t = 1.0
        else:
            frame_dur = 1.0 / (max(1.0, float(self.cfg["anim_fps"])) * STATE_SPEED.get("climbing", 1.0))
            part = min(1.0, self.anim_accum / frame_dur) if self.current_state == "climbing" else 0.0
            t = (self.frame_idx["climbing"] + part) / (n - 1)
        t = max(0.0, min(1.0, t))
        (sx, sy), (ex, ey) = self.climb_over["start"], self.climb_over["end"]
        self._set_foot_x(sx + (ex - sx) * t)
        self.y = self._top_from_feet(sy + (ey - sy) * t)

    def _finish_climb_over(self):
        """Анимация залезания закончилась: стоит на верху окна и идёт дальше."""
        over = self.climb_over
        if over is None:
            return
        hwnd, T, wfx = over["hwnd"], over["T"], over["walk_fx"]
        self._stop_climb()
        self._set_foot_x(wfx)
        self.y = self._top_from_feet(T)
        s = self._top_is_free(hwnd, wfx)
        if s is None:
            self._start_fall(0.0)
            return
        self.current_surface = s
        self.frame_idx["walk"] = 0
        self.anim_accum = 0.0

    def _finish_climb(self, win):
        """Долез до верха окна (без анимации залезания): встаёт на верхний край."""
        hwnd = self.climb_target
        fx = self._top_spot(win)
        L, T, R, B = win
        s = self._top_is_free(hwnd, fx)
        if s is None:
            self._start_fall(0.0)  # наверху некуда встать — срывается со стенки и падает
            self.direction = -self.direction
            return
        self._stop_climb()
        self._set_foot_x(fx)
        self.y = self._top_from_feet(T)
        self.current_surface = s
        self.frame_idx["walk"] = 0
        self.anim_accum = 0.0

    # ---------------------------------------------------------- прыжок вниз
    def _start_jump(self, hwnd):
        """Стоит на краю окна и начинает анимацию прыжка вниз."""
        self.jumping = True
        self.jump_launched = False
        self.jump_from = hwnd
        self.vx = 0.0
        self.vy = 0.0
        self.frame_idx["down"] = 0
        self.anim_accum = 0.0

    def _tick_jump(self, dt):
        """Прыжок: сначала толчок на краю, потом полёт вперёд и вниз."""
        frames = self.sprites.get("down", ([], []))[0]
        n = max(1, len(frames))
        takeoff = max(0.0, min(0.9, float(self.cfg.get("jump_takeoff", 0.35))))

        if not self.jump_launched:
            # Пока толкается — стоит на краю окна (если окно на месте)
            surfaces = self._get_surfaces(0.2)
            match = self._match_current_surface(surfaces)
            if match is None:
                # окно убрали из-под ног — просто падает
                self._start_fall(0.0)
                return
            self.current_surface = match
            self.y = self._top_from_feet(match[1])
            if self.frame_idx["down"] >= int(n * takeoff):
                body = float(self.cfg["body_height"])
                self.jump_launched = True
                self.current_surface = None
                self.vx = self.direction * float(self.cfg.get("jump_forward", 1.0)) * body
                self.vy = -float(self.cfg.get("jump_lift", 0.0)) * body
            return

        # Полёт: та же физика, что и у падения (приземление -> _land,
        # там прыжок выключается и он встаёт), но анимация — прыжок
        self._tick_fall(dt)

    def _finish_jump(self):
        """Анимация прыжка кончилась, а он ещё в воздухе -> анимация падения."""
        if not self.jump_launched:
            # анимация короче толчка — всё равно прыгаем
            body = float(self.cfg["body_height"])
            self.vx = self.direction * float(self.cfg.get("jump_forward", 1.0)) * body
            self.vy = -float(self.cfg.get("jump_lift", 0.0)) * body
        self.current_surface = None
        self._start_fall(self.vy, keep_vx=True)
