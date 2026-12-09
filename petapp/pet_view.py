import ctypes
import math
import random
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QColor, QCursor, QLinearGradient, QPainter, QPen, QPolygonF
from PyQt6.QtCore import QPointF, QRectF, Qt
from .config import (
    DANCE_STATES,
    HIT_ALPHA,
    HIT_PAD,
    IS_WINDOWS,
    SIT_STATE,
    STATE_FOLDERS,
    STATE_SPEED,
    STEP_SOUND_CFG,
    WALK_EXTRA_STATES,
    save_config,
)
from .transparency import PEREVOD_STATE, TRANSP_STATE
from .sprites import _pose_log
from .config import IS_WINDOWS

if IS_WINDOWS:
    from .winhooks import _u32


class PetViewMixin:
    # ---------------------------------------------------------------- анимация
    def _idle_wanted(self):
        """Нужна ли сейчас ПОЗА ОЖИДАНИЯ (папка idle).
        Для любой новой функции, где питомец просто стоит и ждёт и поза не задана,
        достаточно добавить условие сюда (например `or self.my_new_mode`)."""
        return bool(self.trim_open)

    def _idle_enter(self):
        """Плавно переключиться в позу ожидания (если папка idle есть)."""
        if not self._has_pool("idle") or self.current_state == "idle":
            return
        st = self.current_state
        self._align_switch(st, self.frame_idx.get(st, 0), "idle", 0)
        self.frame_idx["idle"] = 0
        self.anim_accum = 0.0

    def _idle_leave(self):
        """Вернуться из позы ожидания к ходьбе."""
        if self.current_state == "idle" and not self._idle_wanted():
            self._align_switch("idle", self.frame_idx.get("idle", 0), "walk", 0)
            self.frame_idx["walk"] = 0
            self.anim_accum = 0.0

    def _select_state(self):
        if self.dragging and self._has_pool("hang"):
            return "hang"
        if self.jumping and self._has_pool("down"):
            return "down"
        if self.falling and self._has_pool("fall"):
            return "fall"
        if self.standing_up and self._has_pool("standup"):
            return "standup"
        if self.climbing and self.climb_over is not None and self._has_pool("climbing"):
            return "climbing"
        if self.climbing and self._has_pool("climb"):
            return "climb"
        if self._sit_mode:
            if self._sit_walking:
                return "walk"       # на экране что-то во весь экран: идёт в угол
            if self._has_pool(SIT_STATE):
                return SIT_STATE    # дошёл до угла: сидит на стульчике
        if self._idle_wanted() and self._has_pool("idle"):
            return "idle"   # поза ожидания (папка idle) — по умолчанию для всех «стоячих» функций
        if self.transparency and self._has_pool(TRANSP_STATE):
            return TRANSP_STATE
        if self.translating and self._has_pool(PEREVOD_STATE):
            return PEREVOD_STATE
        if self.dancing and self.dance_state and self._has_pool(self.dance_state):
            return self.dance_state
        if self.looking and self.look_reason == "idle" and self._has_pool("udivlenie"):
            return "udivlenie"  # случайный осмотр при ходьбе -> анимация из папки udivlenie
        if self.looking and self._has_pool("look"):
            return "look"
        if self.tripping and self._has_pool("trip"):
            return "trip"
        if self.menu_open and self.hook_arrived and self._has_pool("hook"):
            return "hook"
        if self.mouse_hover_stop and self._has_pool("miska_stop"):
            return "miska_stop"
        return "walk"

    def _pick_walk_variant(self):
        """Питомец начал идти: случайно выбирает одну из анимаций ходьбы (подпапки frames)."""
        if not WALK_EXTRA_STATES or not self.has_frames:
            return
        names = [st for st in ["walk"] + WALK_EXTRA_STATES
                 if (st == "walk" and self._walk_orig_pool is not None and self._walk_orig_sprites[0])
                 or (st != "walk" and self.pools.get(st) is not None and self._has_pool(st))]
        if len(names) < 2:
            return
        name = random.choice(names)
        if name == self._walk_variant:
            return
        sprites = dict(self.sprites)    # копия: словарь может лежать в кэше масштабов
        if name == "walk":
            self.pools["walk"] = self._walk_orig_pool
            sprites["walk"] = self._walk_orig_sprites
            self.walk_scale = self._walk_orig_scale
        else:
            self.pools["walk"] = self.pools[name]
            sprites["walk"] = self.sprites[name]
            self.walk_scale = self._walk_scales.get(name, self._walk_orig_scale)
        self.sprites = sprites
        self._walk_variant = name
        self.frame_idx["walk"] = 0

    def _set_frame(self, pix):
        """Ставит кадр, только если он другой: тиков 66 в секунду, а кадров анимации всего 24."""
        key = pix.cacheKey()
        if key != getattr(self, "_frame_key", None):
            self._frame_key = key
            self.label.setPixmap(pix)

    def _update_visuals(self, dt: float):
        state = self._select_state()
        if state != self.current_state:
            if state == "walk":
                self._pick_walk_variant()
            self.anim_accum = 0.0
            self._start_blend()
        self.current_state = state

        # стульчик: плавно появляется, пока сидит, и быстро исчезает, когда встал
        want = 1.0 if (self._sit_mode and state == SIT_STATE) else 0.0
        if self._chair_alpha != want:
            speed = 1.0 / 0.35 if want > self._chair_alpha else 1.0 / 0.15
            if want > self._chair_alpha:
                self._chair_alpha = min(want, self._chair_alpha + dt * speed)
            else:
                self._chair_alpha = max(want, self._chair_alpha - dt * speed)
            self.update()
        elif want > 0.0:
            # стульчик едет за фигурой — перерисовываем, только когда сменился кадр или сторона
            chair_key = (self.frame_idx.get(SIT_STATE, 0), self.direction)
            if chair_key != getattr(self, "_chair_key", None):
                self._chair_key = chair_key
                self.update()

        if not self.has_frames:
            if not self.falling and not self.dragging:
                self.step_phase += dt * 12.0
            self.update()
            return

        frames, mirrored = self.sprites.get(state, ([], []))
        if not frames:
            for st in STATE_FOLDERS:
                if self.sprites[st][0]:
                    frames, mirrored = self.sprites[st]
                    break

        if self.trim_open and state == "walk" and frames:
            # открыта рамка обрезки: стоит спокойно на первом кадре ходьбы
            self.frame_idx["walk"] = 0
            self._set_frame(mirrored[0] if self.direction == 1 else frames[0])
            self._sync_sound("trim")
            return

        # Кадры меняются по реальному времени, а не по числу тиков таймера:
        # таймер Windows неровный, из-за этого кадры раньше то тормозили, то спешили.
        frame_dur = 1.0 / (max(1.0, float(self.cfg["anim_fps"])) * STATE_SPEED.get(state, 1.0))
        self.anim_accum += dt
        steps = 0
        while self.anim_accum >= frame_dur and steps < 4:
            self.anim_accum -= frame_dur
            steps += 1
            if state == "standup":
                if self.frame_idx["standup"] + 1 < len(frames):
                    self.frame_idx["standup"] += 1
                else:
                    self.standing_up = False
                    self._align_switch("standup", self.frame_idx["standup"], "walk", 0)
                    self.frame_idx["walk"] = 0
                    break
            elif state == "climbing":
                if self.frame_idx["climbing"] + 1 < len(frames):
                    self.frame_idx["climbing"] += 1
                else:
                    # залез на верх окна -> встаёт на него и идёт дальше
                    self._finish_climb_over()
                    self._apply_position()
                    self._start_blend()
                    state = self._select_state()  # "walk" (или "fall")
                    frames, mirrored = self.sprites.get(state, (frames, mirrored))
                    if not frames:
                        frames, mirrored = self.sprites["climbing"]
                    self.current_state = state
                    self.anim_accum = 0.0
                    break
            elif state == "down":
                if self.frame_idx["down"] + 1 < len(frames):
                    self.frame_idx["down"] += 1
                else:
                    # прыжок кончился, он ещё в воздухе -> падение
                    self._finish_jump()
                    self._start_blend()
                    state = self._select_state()  # "fall"
                    frames, mirrored = self.sprites.get(state, (frames, mirrored))
                    if not frames:
                        frames, mirrored = self.sprites["down"]
                    self.current_state = state
                    self.anim_accum = 0.0
                    break
            elif state == "trip":
                if self.frame_idx["trip"] + 1 < len(frames):
                    self.frame_idx["trip"] += 1
                else:
                    # споткнулся -> сразу идёт дальше (без анимации вставания)
                    self.tripping = False
                    self.standing_up = False
                    self._align_switch("trip", self.frame_idx["trip"], "walk", 0)
                    self.frame_idx["walk"] = 0
                    self.anim_accum = 0.0
                    break
            elif state == "udivlenie":
                if self.frame_idx["udivlenie"] + 1 < len(frames):
                    self.frame_idx["udivlenie"] += 1
                else:
                    # удивился один раз -> идёт дальше
                    self._finish_look()
                    self._start_blend()
                    state = self._select_state()  # "walk"
                    frames, mirrored = self.sprites.get(state, (frames, mirrored))
                    if not frames:
                        frames, mirrored = self.sprites["udivlenie"]
                    self.current_state = state
                    break
            elif state == "look":
                if self.frame_idx["look"] + 1 < len(frames):
                    self.frame_idx["look"] += 1
                else:
                    self.look_count += 1
                    if self.look_count >= max(1, int(self.cfg.get("look_repeats", 1))):
                        self._finish_look()
                        self._start_blend()
                        state = self._select_state()  # "climb" или "walk"
                        frames, mirrored = self.sprites.get(state, (frames, mirrored))
                        if not frames:
                            frames, mirrored = self.sprites["look"]
                        self.current_state = state
                        break
                    self.frame_idx["look"] = 0
            elif state == TRANSP_STATE:
                # поза режима прозрачности играет по кругу всё время, пока режим включён
                self.frame_idx[state] = (self.frame_idx[state] + 1) % len(frames)
            elif state == SIT_STATE:
                if self.cfg.get("sit_loop", True):
                    self.frame_idx[state] = (self.frame_idx[state] + 1) % len(frames)
                else:
                    self.frame_idx[state] = min(self.frame_idx[state] + 1, len(frames) - 1)
            elif state in DANCE_STATES:
                if self.frame_idx[state] + 1 < len(frames):
                    self.frame_idx[state] += 1
                else:
                    # клип кончился: либо следующий танец, либо конец (музыка стихла)
                    old = state
                    self._dance_clip_done()
                    self._start_blend()
                    state = self._select_state()
                    frames, mirrored = self.sprites.get(state, (frames, mirrored))
                    if not frames:
                        frames, mirrored = self.sprites[old]
                    self.current_state = state
                    self.anim_accum = 0.0
                    break
            else:
                self.frame_idx[state] = (self.frame_idx[state] + 1) % len(frames)
                if state in STEP_SOUND_CFG:
                    self._step_sound_check(state, len(frames))
        if steps >= 4:
            self.anim_accum = 0.0

        # смена анимации: подбираем кадр входа, максимально близкий к текущей позе
        if self._xf is not None and not self._xf["matched"]:
            self._xf["matched"] = True
            if state == self._xf["state"]:
                self._xf = None
            else:
                try:
                    self._match_entry(state)
                except Exception:  # noqa: BLE001
                    import traceback
                    _pose_log("ОШИБКА в _match_entry:\n" + traceback.format_exc())

        idx = self.frame_idx[state] % len(frames)
        pix = mirrored[idx] if self.direction == 1 else frames[idx]

        # старая анимация продолжает играть и плавно уходит в новую
        try:
            pix = self._xfade(pix, state, idx, dt)
        except Exception:  # noqa: BLE001
            import traceback
            _pose_log("ОШИБКА в _xfade:\n" + traceback.format_exc())
            self._xf = None

        self._set_frame(pix)
        self._sync_sound(state)

    def _paint_chair(self):
        """Деревянная табуретка (вид сбоку) под сидящим питомцем. Рисуется ПОД фигурой: окно
        питомца прозрачное, фигура лежит сверху, поэтому сиденье частично закрыто ею."""
        alpha = max(0.0, min(1.0, self._chair_alpha))
        if alpha <= 0.01:
            return
        st = SIT_STATE
        f = float(self.direction)                       # 1 — смотрит вправо, -1 — влево
        h = float(self.cfg["body_height"])
        k = h * float(self.cfg.get("sit_chair_scale", 1.0))
        idx = self.frame_idx.get(st, 0)
        cx = (self.canvas_w / 2.0 - f * self._frame_metric(st, "fx_off", idx)
              + f * float(self.cfg.get("sit_chair_dx", 0.0)) - f * 0.05 * k)   # сиденье под тазом, чуть позади центра фигуры
        canvas_floor = self.canvas_h - self._feet_offset() + float(self.cfg.get("sit_chair_dy", 0.0))
        floor = canvas_floor - self._sit_lift()          # пол табуретки = самый низ экрана, там же стоят ноги
        seat_h = h * float(self.cfg.get("sit_chair_seat", 0.27))
        seat_y = canvas_floor - seat_h                   # верх сиденья (под фигурой, как и раньше)

        sw = 0.42 * k                                     # ширина сиденья
        sth = 0.065 * k                                   # толщина доски сиденья
        lw_top = 0.055 * k                                # толщина ножки сверху
        lw_bot = 0.040 * k                                # и снизу
        splay = 0.045 * k                                 # на сколько ножки расходятся книзу
        line = QPen(QColor(48, 28, 12, 230), max(1.2, 0.007 * k))

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(alpha)

        # мягкая тень на полу
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 80))
        p.drawEllipse(QRectF(cx - sw * 0.75, floor - 0.016 * k, sw * 1.5, 0.045 * k))

        dark = QColor(92, 56, 26)
        mid = QColor(140, 90, 42)
        light = QColor(184, 128, 68)

        def leg(x_top, col, shift=0.0):
            """Ножка от низа сиденья до пола; расходится наружу книзу и чуть сужается."""
            side = 1.0 if x_top >= cx else -1.0
            xt = x_top + shift
            xb = xt + side * splay
            y_top = seat_y + sth * 0.5
            poly = QPolygonF([QPointF(xt - lw_top / 2.0, y_top), QPointF(xt + lw_top / 2.0, y_top),
                              QPointF(xb + lw_bot / 2.0, floor), QPointF(xb - lw_bot / 2.0, floor)])
            p.setPen(line)
            p.setBrush(col)
            p.drawPolygon(poly)
            return xt, xb

        inset = sw / 2.0 - lw_top * 0.9
        depth = f * 0.05 * k                              # дальние ножки сдвинуты — получается объём
        # дальние ножки (темнее)
        leg(cx - inset, dark, depth)
        leg(cx + inset, dark, depth)
        # ближние ножки
        l_top, l_bot = leg(cx - inset, mid)
        r_top, r_bot = leg(cx + inset, mid)

        # перекладина между ближними ножками
        bar_y = floor - (floor - seat_y) * 0.36
        bt = 0.030 * k
        k0 = (bar_y - seat_y) / max(1.0, floor - seat_y)
        xl = l_top + (l_bot - l_top) * k0
        xr = r_top + (r_bot - r_top) * k0
        p.setPen(line)
        p.setBrush(dark)
        p.drawRect(QRectF(min(xl, xr), bar_y, abs(xr - xl), bt))

        # сиденье: толстая деревянная доска, сверху светлая кромка
        seat = QRectF(cx - sw / 2.0, seat_y, sw, sth)
        grad = QLinearGradient(seat.topLeft(), seat.bottomLeft())
        grad.setColorAt(0.0, light)
        grad.setColorAt(1.0, mid)
        p.setPen(line)
        p.setBrush(grad)
        p.drawRoundedRect(seat, 0.018 * k, 0.018 * k)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(214, 164, 96, 200))
        p.drawRoundedRect(QRectF(seat.left() + 0.02 * k, seat_y + 0.008 * k, sw - 0.04 * k, 0.014 * k),
                          0.007 * k, 0.007 * k)
        p.end()

    def paintEvent(self, event):
        if self.has_frames:
            # Почти невидимая «зона попадания» вокруг питомца. Окно прозрачное, а Windows
            # пропускает клик сквозь пиксели с нулевой прозрачностью — отсюда системное меню,
            # если чуть промахнулся. Заливаем вокруг фигуры прямоугольник с alpha=HIT_ALPHA:
            # глазом его не видно, а клик теперь ловит питомец.
            if HIT_PAD > 0 and HIT_ALPHA > 0:
                try:
                    half = self.body_half_w * 1.25 + HIT_PAD
                    cx = self.canvas_w / 2.0
                    feet = self.canvas_h - self._feet_offset()
                    top = feet - float(self.cfg["body_height"]) - HIT_PAD
                    bottom = feet + HIT_PAD
                    hp = QPainter(self)
                    hp.fillRect(QRectF(cx - half, top, 2.0 * half, bottom - top),
                                QColor(0, 0, 0, HIT_ALPHA))
                    hp.end()
                except Exception:  # noqa: BLE001
                    pass
            if self._chair_alpha > 0.01:
                try:
                    self._paint_chair()
                except Exception:  # noqa: BLE001
                    import traceback
                    _pose_log("ОШИБКА в _paint_chair:\n" + traceback.format_exc())
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bob = int(abs(math.sin(self.step_phase)) * 6)
        painter.setBrush(QColor(70, 150, 255))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(20, 20 - bob, 40, 40)
        leg_offset = int(math.sin(self.step_phase) * 8)
        painter.setBrush(QColor(30, 80, 180))
        painter.drawRect(28 + leg_offset, 55 - bob, 8, 16)
        painter.drawRect(44 - leg_offset, 55 - bob, 8, 16)
        painter.end()

    def keyPressEvent(self, event):
        key = event.key()
        if IS_WINDOWS:
            key = self._VK_TO_KEY.get(event.nativeVirtualKey(), key)

        if key == Qt.Key.Key_Escape:
            if self.mode_picker.isVisible():
                self._mode_picker_close()   # Esc при открытом выборе — закрыть его
                return
            if self.sketch_panel.isVisible():
                self._sketch_close()     # Esc при открытой дощечке — закрыть без сохранения
                return
            if self.trim_open:
                if not self._trim_busy:
                    self._trim_close()   # Esc при открытой рамке — просто закрыть рамку
                return
            QApplication.quit()
            return
        if key == Qt.Key.Key_Up:
            self.cfg["feet_adjust"] = float(self.cfg["feet_adjust"]) - 1.0
        elif key == Qt.Key.Key_Down:
            self.cfg["feet_adjust"] = float(self.cfg["feet_adjust"]) + 1.0
        elif key in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight):
            st = self.current_state
            delta = -0.05 if key == Qt.Key.Key_BracketLeft else 0.05
            val = self.cfg["scales"].get(st, 1.0) + delta
            self.cfg["scales"][st] = round(max(0.25, min(3.0, val)), 2)
            self._build_sprites(keep_feet=True)
            self._write_debug()
        elif key in (Qt.Key.Key_Minus, Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            delta = -5 if key == Qt.Key.Key_Minus else 5
            self.cfg["body_height"] = max(40, min(600, int(self.cfg["body_height"]) + delta))
            self._build_sprites(keep_feet=True)
            self._write_debug()
        elif key in (Qt.Key.Key_Comma, Qt.Key.Key_Period):
            delta = -2.0 if key == Qt.Key.Key_Comma else 2.0
            self.cfg["anim_fps"] = max(4.0, min(60.0, float(self.cfg["anim_fps"]) + delta))
        elif key in (Qt.Key.Key_Semicolon, Qt.Key.Key_Apostrophe):
            delta = -0.03 if key == Qt.Key.Key_Semicolon else 0.03
            if self.current_state == "climb":
                self.cfg["climb_speed"] = round(
                    max(0.05, min(3.0, float(self.cfg["climb_speed"]) + delta)), 2)
            else:
                self.cfg["stride"] = round(max(0.2, min(3.0, float(self.cfg["stride"]) + delta)), 2)
        else:
            super().keyPressEvent(event)
            return

        if self.current_surface is not None and not self.falling:
            self.y = self._top_from_feet(self.current_surface[1])
            self._apply_position()
        self.update()   # зона попадания зависит от высоты/размера
        save_config(self.cfg)

    # ------------------------------------------------------------------- мышь
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.falling = False
            self.standing_up = False
            self.dancing = False
            self._dance_pending = False
            self.mouse_hover_stop = False
            self._stop_look()
            self._stop_climb()
            self.tripping = False
            self.jumping = False
            self.jump_launched = False
            self.jump_from = None
            self.vx = 0.0
            self.vy = 0.0
            self.current_surface = None
            self.frame_idx["hang"] = 0
            self.anim_accum = 0.0
            gp = event.globalPosition()
            self.drag_offset = QPointF(gp.x() - self.x, gp.y() - self.y)
            self._drag_lost = 0
            self.activateWindow()
            self.setFocus()
        elif event.button() == Qt.MouseButton.RightButton:
            if self.dragging:
                # ПКМ, пока держишь ЛКМ: раньше открывалось меню, оно «съедало»
                # отпускание левой кнопки — и питомец навсегда оставался «в руке»
                return
            self._show_menu(event.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, event):
        """Двойной клик ЛКМ по питомцу — выбор «Заметка» / «Стикер» (или закрыть открытое)."""
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if not self.cfg.get("sticker_tool", True):
            return
        if self.sketch_panel.isVisible():
            self._sketch_close()
        elif self.mode_picker.isVisible():
            self._mode_picker_close()
        else:
            self._mode_picker_open()

    def mouseMoveEvent(self, event):
        if self.dragging:
            gp = event.globalPosition()
            self.x = gp.x() - self.drag_offset.x()
            self.y = gp.y() - self.drag_offset.y()
            self._apply_position()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.dragging:
            self._end_drag()

    @staticmethod
    def _left_button_down():
        """Зажата ли левая кнопка мыши прямо сейчас (по-настоящему, у системы)."""
        if IS_WINDOWS:
            try:
                # если в Windows кнопки мыши поменяны местами — «левая» это правая физическая
                swapped = bool(ctypes.windll.user32.GetSystemMetrics(23))   # SM_SWAPBUTTON
                vk = 0x02 if swapped else 0x01                               # VK_RBUTTON / VK_LBUTTON
                return bool(_u32.GetAsyncKeyState(vk) & 0x8000)
            except Exception:  # noqa: BLE001
                pass
        return bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton)

    def _end_drag(self):
        """Отпустили питомца: он падает вниз, на ближайшую поверхность."""
        if not self.dragging:
            return
        self.dragging = False
        # отпустили на другом мониторе — теперь питомец живёт там
        self._adopt_screen(QApplication.screenAt(QCursor.pos()))
        self._clamp_foot_to_screen()
        if self._feet_y() > self.ground_y:
            self.y = self._top_from_feet(self.ground_y)
        self._surfaces = None
        self._start_fall(0.0)
        self._apply_position()
        # звук падения — сразу в момент отпускания, не дожидаясь следующего кадра
        self._sync_sound(self._select_state())
