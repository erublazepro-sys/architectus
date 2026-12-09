import time
from .song import DANCE_QUICK_START, _song_log
from .config import (
    DANCE_STATES,
    GRAVITY,
    HEIGHT_TARGETS,
    MAX_FALL_SPEED,
    MIN_SURFACE_W,
    MIN_WINDOW_H,
    MIN_WINDOW_W,
    STATE_FOLDERS,
    WALK_EXTRA_STATES,
    WALK_RAMP_SEC,
    enum_real_windows,
    subtract_interval,
)
from .sprites import render_layouts


class PetMovementMixin:
    # ------------------------------------------------------------------ спрайты
    def _build_sprites(self, keep_feet: bool):
        if keep_feet:
            old_fx = self._foot_x()
            old_fy = self._feet_y()

        if self._walk_orig_pool is not None:
            self.pools["walk"] = self._walk_orig_pool   # пересборка идёт по исходной ходьбе, не по подменённому варианту
        available = [st for st, p in self.pools.items() if p is not None]
        if not available:
            self.has_frames = False
            self.sprites = {st: ([], []) for st in STATE_FOLDERS}
            self.canvas_w = self.canvas_h = 90
            self.feet_base = 19.0
            self.body_half_w = 22.0
            self.label.hide()
        else:
            self.has_frames = True
            cache_key = (
                round(self.dpr, 4), float(self.cfg["body_height"]),
                tuple(sorted(self.cfg["scales"].items())),
            )
            cached = self._sprite_cache_by_dpr.get(cache_key)
            if cached is not None:
                # Такой масштаб (монитор) уже встречался в этом запуске — кадры уже готовы,
                # пересчитывать и сглаживать их заново (и тем самым лагать) не нужно.
                (self.sprites, self.canvas_w, self.canvas_h, self.feet_base,
                 self.walk_scale, self.trip_scale, self.climb_wall_dist,
                 self.body_half_w, self._walk_scales) = cached
                self._log_lines = [ln for ln in self._log_lines if not ln.startswith("[кэш ")]
                self._log_lines.append("[кэш кадров] этот масштаб экрана уже считали — взяли готовое, без пересчёта")
            else:
                body_h = float(self.cfg["body_height"])
                scales = {}
                user = self.cfg["scales"]

                # Старый способ (по высоте фигуры в пикселях, зависит от позы)
                def by_height(st):
                    return body_h * HEIGHT_TARGETS[st] / max(1.0, self.pools[st]["ref"])

                # Новый способ: ЕДИНЫЙ масштаб в "пикселях экрана на метр".
                # Берём анимацию, где персонаж стоит во весь рост (ходьба),
                # по ней задаём рост body_height, и ВСЕ остальные анимации
                # получают ровно тот же масштаб на метр -> одинаковый размер.
                metric = [st for st in available if self.pools[st].get("px_per_m")]
                screen_ppm = None
                # Эталон роста — только анимация, где он СТОИТ во весь рост. Сидя (prozrachnost),
                # вися, падая или карабкаясь он ниже/выше роста, и всё остальное съехало бы по размеру.
                for st in ("walk", "look", "udivlenie", "hook", "standup", "idle") + tuple(DANCE_STATES):
                    if st in metric:
                        screen_ppm = by_height(st) * self.pools[st]["px_per_m"]
                        self._log_lines.append(f"[эталон роста] {st} (по нему все анимации с px_per_m)")
                        break
                for st in available:
                    ppm = self.pools[st].get("px_per_m")
                    if screen_ppm and ppm:
                        base = screen_ppm / ppm
                    else:
                        base = by_height(st)
                    scales[st] = base * user.get("walk" if st in WALK_EXTRA_STATES else st, 1.0)

                self._log_lines = [ln for ln in self._log_lines if not ln.startswith("[кэш ")]
                self.sprites, self.canvas_w, self.canvas_h, self.feet_base = render_layouts(
                    self.pools, scales, self.dpr, self._log_lines.append
                )
                self.walk_scale = scales.get("walk", 1.0)
                self._walk_scales = {st: scales.get(st, self.walk_scale)
                                     for st in ["walk"] + WALK_EXTRA_STATES}
                self.trip_scale = scales.get("trip", 1.0)
                if "climb" in available:
                    self.climb_wall_dist = self.pools["climb"].get("wall_dist", 20.0)
                ref_st = "walk" if "walk" in available else available[0]
                self.body_half_w = max(
                    8.0, self.pools[ref_st]["median_w"] * scales[ref_st] / 2.0 * 0.8
                )

                self._log_lines = [ln for ln in self._log_lines if not ln.startswith("Масштаб")]
                for st in available:
                    self._log_lines.append(
                        f"Масштаб [{st}]: {scales[st]:.3f} "
                        f"(на экране ~{self.pools[st]['ref'] * scales[st]:.0f} px)"
                    )
                self._log_lines.append(f"Масштаб: холст {self.canvas_w}x{self.canvas_h}")
                self._sprite_cache_by_dpr[cache_key] = (
                    self.sprites, self.canvas_w, self.canvas_h, self.feet_base,
                    self.walk_scale, self.trip_scale, self.climb_wall_dist,
                    self.body_half_w, self._walk_scales,
                )
            # после пересборки в слоте "walk" снова исходный вариант; выберем новый при следующей ходьбе
            self._walk_orig_sprites = self.sprites.get("walk", ([], []))
            self._walk_orig_scale = self.walk_scale
            self._walk_variant = "walk"
            if self._walk_orig_pool is not None:
                self.pools["walk"] = self._walk_orig_pool
            self.label.show()

        self.resize(self.canvas_w, self.canvas_h)
        self.label.resize(self.canvas_w, self.canvas_h)

        if keep_feet:
            self._set_foot_x(old_fx)
            self.y = self._top_from_feet(old_fy)
            self._apply_position()

        self._update_visuals(0.0)
        self.update()

    # ---------------------------------------------------------------- геометрия
    def _feet_offset(self) -> float:
        return self.feet_base + float(self.cfg["feet_adjust"])

    def _feet_y(self, top_y=None) -> float:
        top = self.y if top_y is None else top_y
        return top + self.canvas_h - self._feet_offset()

    def _top_from_feet(self, feet_y: float) -> float:
        return feet_y - (self.canvas_h - self._feet_offset())

    def _foot_x(self) -> float:
        return self.x + self.canvas_w / 2.0

    def _set_foot_x(self, fx: float):
        self.x = fx - self.canvas_w / 2.0

    def _clamp_foot_to_screen(self):
        margin = self.body_half_w
        fx = max(self.screen_left + margin, min(self.screen_right - margin, self._foot_x()))
        self._set_foot_x(fx)

    def _apply_position(self):
        self.move(int(round(self.x)), int(round(self.y)))

    def _to_logical(self, px: float, py: float):
        return (
            self.origin_x + (px - self.origin_x) / self.dpr,
            self.origin_y + (py - self.origin_y) / self.dpr,
        )

    def _frame_metric(self, state: str, key: str, idx: int) -> float:
        """Положение фигуры в кадре idx анимации state (см. render_layouts)."""
        pool = self.pools.get(state)
        if pool is None:
            return 0.0
        vals = pool.get(key) or []
        if not vals:
            return 0.0
        return float(vals[idx % len(vals)])

    # -------------------------------------------------------------- поверхности
    def _compute_surfaces(self):
        if self._sit_mode:
            # полный экран: окна под ним не видны, питомец ходит/падает только по полу
            self._windows = []
            return [(self.screen_left, self.ground_y, self.screen_right, "ground")]
        surfaces = []
        above = []
        windows = []
        # над окном должно хватать места на рост питомца, иначе он ходил бы за краем экрана
        head_room = float(self.cfg["body_height"]) * 0.9
        for hwnd, l, t, r, b in enum_real_windows(int(self.winId())):
            L, T = self._to_logical(l, t)
            R, B = self._to_logical(r, b)
            if R - L >= MIN_WINDOW_W and B - T >= MIN_WINDOW_H:
                windows.append((L, T, R, B, hwnd))

            if (
                R - L >= MIN_WINDOW_W
                and B - T >= MIN_WINDOW_H
                and self.screen_top + head_room <= T < self.ground_y - 10
            ):
                spans = [(max(L, self.screen_left), min(R, self.screen_right))]
                spans = [s for s in spans if s[1] > s[0]]
                for al, at, ar, ab in above:
                    if not spans:
                        break
                    if at <= T < ab:
                        spans = subtract_interval(spans, al, ar)
                for sl, sr in spans:
                    if sr - sl >= MIN_SURFACE_W:
                        surfaces.append((sl, T, sr, hwnd))

            above.append((L, T, R, B))

        surfaces.append((self.screen_left, self.ground_y, self.screen_right, "ground"))
        self._windows = windows
        return surfaces

    def _get_surfaces(self, max_age: float):
        now = time.monotonic()
        if self._surfaces is None or now - self._surfaces_time > max_age:
            self._surfaces = self._compute_surfaces()
            self._surfaces_time = now
        return self._surfaces

    def _match_current_surface(self, surfaces):
        if self.current_surface is None:
            return None
        key = self.current_surface[3]
        fx = self._foot_x()
        for s in surfaces:
            if s[3] == key and s[0] - 2.0 <= fx <= s[2] + 2.0:
                return s
        return None

    def _find_window(self, hwnd):
        """Прямоугольник окна hwnd из последнего списка окон (или None)."""
        for L, T, R, B, h in self._windows:
            if h == hwnd:
                return (L, T, R, B)
        return None

    # ------------------------------------------------------------------ физика
    def _has_pool(self, st):
        return bool(self.sprites.get(st, ([], []))[0])

    def _start_fall(self, vy: float = 0.0, keep_vx: bool = False):
        if self.current_state != "fall":
            # не даём фигуре боком "прыгнуть" в момент начала падения
            self._align_switch(self.current_state, self.frame_idx[self.current_state], "fall", 0)
        self.falling = True
        self.standing_up = False
        self.dancing = False
        self.mouse_hover_stop = False
        self._stop_look()
        self._stop_climb()
        self.jumping = False
        self.jump_launched = False
        if not keep_vx:
            self.vx = 0.0
            self.jump_from = None
        self.tripping = False
        self.current_surface = None
        self.frame_idx["fall"] = 0
        self.anim_accum = 0.0
        self.vy = vy

    def _land(self, surface):
        self.y = self._top_from_feet(surface[1])
        self.vy = 0.0
        self.vx = 0.0
        self.falling = False
        self.jumping = False
        self.jump_launched = False
        self.jump_from = None
        self.current_surface = surface
        self.anim_accum = 0.0
        to_state = "standup" if self._has_pool("standup") else "walk"
        # приземлился -> подгоняем фигуру так, чтобы не было бокового скачка
        self._align_switch(self.current_state, self.frame_idx[self.current_state], to_state, 0)
        if self._has_pool("standup"):
            self.standing_up = True
            self.frame_idx["standup"] = 0
        else:
            self.standing_up = False

    def _tick_fall(self, dt):
        if self.vx:
            # после прыжка ещё летит немного вперёд
            self._set_foot_x(self._foot_x() + self.vx * dt)
            fx = self._foot_x()
            if fx <= self.screen_left + self.body_half_w or fx >= self.screen_right - self.body_half_w:
                self.vx = 0.0
        self._clamp_foot_to_screen()
        surfaces = self._get_surfaces(0.1)

        prev_feet = self._feet_y()
        self.vy = min(self.vy + GRAVITY * dt, MAX_FALL_SPEED)
        new_top = self.y + self.vy * dt
        new_feet = self._feet_y(new_top)
        fx = self._foot_x()

        best = None
        for s in surfaces:
            s_left, s_top, s_right, key = s
            if key == self.jump_from:
                continue  # на окно, с которого спрыгнул, обратно не встаёт
            if s_left <= fx <= s_right and prev_feet - 1.0 <= s_top <= new_feet:
                if best is None or s_top < best[1]:
                    best = s

        if best is None and new_feet >= self.ground_y:
            best = (self.screen_left, self.ground_y, self.screen_right, "ground")

        if best is not None:
            self._land(best)
        else:
            self.y = new_top

    def _tick_ground(self, dt):
        self._speed_cur = 0.0
        surfaces = self._get_surfaces(0.4)
        match = self._match_current_surface(surfaces)
        if match is None:
            self._start_fall(60.0)
            return

        if abs(match[1] - self.current_surface[1]) > 0.5:
            self.y = self._top_from_feet(match[1])
        self.current_surface = match

        # упал с верёвки из-за меню по ПКМ: приземлился -> идёт к меню и бьёт грушу
        if self._hook_pending:
            hm = self._hook_menu
            if hm is None:
                self._hook_pending = False
            elif hm.isVisible():
                self._hook_pending = False
                self._hook_menu = None
                self.menu_open = True
                self._menu_geometry_ready(hm)

        if self._sit_mode:
            # полный экран: идёт в угол экрана, а там сидит на стульчике и никуда не идёт
            if self._sit_walking and not self.standing_up:
                self._sit_walk_step(dt)
            return

        # мышка наведена на питомца -> стоит и играет позу (папка miska_stop)
        self._update_mouse_stop()
        if self.mouse_hover_stop:
            return

        if self.dancing and (self._dance_blocked() or not self.cfg.get("song_detect", True)
                             or time.monotonic() - self._song.last_loud > 4.0):
            self._dance_stop_now()          # музыки нет — не танцуем
        if (self.standing_up or self.looking or self.trim_open or self.dancing
                or self.transparency or self.translating):
            return  # стоит на месте, пока играет анимация / открыта рамка обрезки / танцует

        # (музыка стихла, пока ждали подходящий момент -> танец отменяется)
        if self._dance_pending and not self.tripping and not self.menu_open:
            if (time.monotonic() > self._dance_pending_until or not self._song.is_playing()
                    or self._dance_blocked()):
                self._dance_pending = False   # слишком долго не получалось / музыка стихла — не танцуем
            else:
                self._begin_dance()
                return

        # Подняли мышкой / уронили во время танца: музыка всё ещё играет -> не ждём, пока
        # Shazam узнает трек заново, а сразу танцуем дальше, как только встал на твёрдое.
        # Быстрый старт: музыка играет без перерыва DANCE_QUICK_START секунд -> танцуем, не дожидаясь
        # распознавания трека (Shazam занимает 8+ секунд, окошко «О, это же» появится позже).
        if (not self._dance_session and not self._dance_pending and self.cfg.get("song_detect", True)
                and not self._dance_blocked() and self._song.playing_for() >= DANCE_QUICK_START):
            self._dance_session = True
            _song_log("быстрый старт танца: музыка играет %.1f с" % self._song.playing_for())
        if self._dance_session and self._dance_blocked():
            self._dance_session = False
        if self._dance_session and not self._dance_pending:
            if self._song.is_playing():
                if (not self.tripping and not self.menu_open and not self.transparency
                        and any(self._has_pool(st) for st in DANCE_STATES)
                        and self.cfg.get("song_detect", True)):
                    self._begin_dance()
                    return
            elif time.monotonic() - self._song.last_loud > 6.0:
                self._dance_session = False   # музыка стихла надолго — «сессия танца» закончилась

        if self.menu_open and not self.tripping:
            self._tick_menu_walk(dt)
            return

        if not self.tripping:
            self._maybe_start_trip(dt)
        if not self.tripping:
            self._maybe_start_idle_look(dt)
            if self.looking:
                return

        s_left, _, s_right, kind = match
        margin = self.body_half_w + 2.0
        min_foot = max(self.screen_left, s_left) + margin
        max_foot = min(self.screen_right, s_right) - margin
        on_window = kind != "ground"

        fx = self._foot_x()
        speed = self._trip_speed() if self.tripping else self._walk_speed()
        if not self.tripping and self._walk_ramp < 1.0:
            # скорость плавно переходит от той, что была, к обычной ходьбе
            self._walk_ramp = min(1.0, self._walk_ramp + dt / WALK_RAMP_SEC)
            r = self._walk_ramp
            f0 = self._ramp_f0
            speed *= f0 + (1.0 - f0) * r * r * (3.0 - 2.0 * r)
        self._speed_cur = speed
        step = speed * dt * self.direction

        # 1) Боковая стенка окна впереди
        wall = self._find_wall_ahead(fx, margin)
        if wall is not None:
            wall_x, win = wall
            stop_x = wall_x - margin * self.direction
            if (self.direction > 0 and fx + step >= stop_x) or (
                self.direction < 0 and fx + step <= stop_x
            ):
                self._set_foot_x(stop_x)
                self._on_edge("wall", win)
                return

        # 2) Край поверхности (обрыв окна или край экрана)
        if max_foot > min_foot:
            at_right = fx >= max_foot and self.direction > 0
            at_left = fx <= min_foot and self.direction < 0
            if at_right or at_left:
                self._set_foot_x(max_foot if at_right else min_foot)
                self._on_edge("cliff" if on_window else "screen", kind if on_window else None)
                return

        self._set_foot_x(fx + step)
