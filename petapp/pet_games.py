from . import i18n
import json
import os
import subprocess
import sys
import time
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QColor
from PyQt6.QtCore import QPoint, QTimer
from .config import BASE_DIR, IS_WINDOWS, SIT_STATE
from .winhooks import (
    GAME_PIDS,
    GAME_POLL_MS,
    GAME_RELEASE_POLLS,
    PREDICTION_GAMES,
    _monitor_of,
    force_topmost,
    foreground_window,
    fullscreen_monitor,
)
from .i18n import T
from .sprites import _pose_log


class PetGamesMixin:
    # ------------------------------------------- мониторы и игровой режим
    def _adopt_screen(self, screen):
        """Делает screen «домашним» монитором питомца: по нему он ходит и падает."""
        if screen is None:
            return
        geo = screen.geometry()
        avail = screen.availableGeometry()
        self.origin_x = float(geo.left())
        self.origin_y = float(geo.top())
        self.screen_left = float(geo.left())
        self.screen_right = float(geo.left() + geo.width())
        self.screen_top = float(geo.top())
        self.screen_bottom = float(geo.top() + geo.height())
        self.ground_y = float(avail.top() + avail.height())
        self._ground_y_normal = self.ground_y
        if self._sit_mode:
            self.ground_y = self.screen_bottom + self._sit_lift()   # сидит на самом низу экрана (панель задач скрыта)
        self._surfaces = None
        dpr = float(screen.devicePixelRatio())
        if abs(dpr - self.dpr) > 1e-3:   # у монитора другой масштаб Windows — пересобираем кадры
            self.dpr = dpr
            self._build_sprites(keep_feet=True)

    def _screen_lost(self):
        """Монитор питомца отключили — переезжает на главный."""
        for scr in QApplication.screens():
            g = scr.geometry()
            if g.left() == int(self.screen_left) and g.top() == int(self.screen_top):
                return
        scr = QApplication.primaryScreen()
        if scr is None:
            return
        self._adopt_screen(scr)
        avail = scr.availableGeometry()
        self._set_foot_x(avail.left() + avail.width() / 2.0)
        self.y = self._top_from_feet(avail.top() + max(80, avail.height() // 4))
        self._start_fall(0.0)
        self._apply_position()

    def _prewarm_sprites(self):
        """Заранее считает кадры для масштаба (dpr) остальных мониторов. Иначе первый переезд питомца
        на монитор с другим масштабом Windows пересчитывает все кадры прямо в момент отпускания
        и всё на секунду зависает. Здесь то же зависание происходит один раз, сразу после запуска
        (или подключения монитора), по одному масштабу за раз, а в кэш кадры уже лежат."""
        try:
            if self.dragging or not self.has_frames:
                QTimer.singleShot(3000, self._prewarm_sprites)
                return
            home = float(self.dpr)
            body_h = float(self.cfg["body_height"])
            scales = tuple(sorted(self.cfg["scales"].items()))
            todo = []
            for scr in QApplication.screens():
                d = float(scr.devicePixelRatio())
                key = (round(d, 4), body_h, scales)
                if abs(d - home) > 1e-3 and key not in self._sprite_cache_by_dpr \
                        and all(abs(d - t) > 1e-3 for t in todo):
                    todo.append(d)
            if not todo:
                return
            d = todo[0]
            fx, fy = self._foot_x(), self._feet_y()
            self.dpr = d
            self._build_sprites(keep_feet=False)      # считает и кладёт в кэш кадры другого монитора
            self.dpr = home
            self._build_sprites(keep_feet=False)      # свой масштаб — из кэша, мгновенно
            self._set_foot_x(fx)
            self.y = self._top_from_feet(fy)
            self._apply_position()
            if len(todo) > 1:
                QTimer.singleShot(1500, self._prewarm_sprites)
        except Exception:  # noqa: BLE001
            import traceback
            _pose_log("ОШИБКА в _prewarm_sprites:\n" + traceback.format_exc())

    def _game_init(self):
        """Игровой режим включён всегда и нигде не показывается (см. GAME_POLL_MS)."""
        self._game_hwnd = 0
        self._game_free_polls = 0
        try:
            QApplication.instance().screenRemoved.connect(
                lambda _s: QTimer.singleShot(300, self._screen_lost))
        except Exception:  # noqa: BLE001
            pass
        try:
            QApplication.instance().screenAdded.connect(
                lambda _s: QTimer.singleShot(2000, self._prewarm_sprites))
        except Exception:  # noqa: BLE001
            pass
        QTimer.singleShot(4000, self._prewarm_sprites)      # кадры других мониторов — заранее, сразу после запуска
        if not IS_WINDOWS:
            return
        self._game_timer = QTimer(self)
        self._game_timer.setInterval(GAME_POLL_MS)
        self._game_timer.timeout.connect(self._game_poll)
        self._game_timer.start()

    def _game_poll(self):
        try:
            fg = foreground_window()
            if fullscreen_monitor(fg):
                self._game_hwnd = fg                     # запомнили окно игры
            gh = self._game_hwnd
            gmon = fullscreen_monitor(gh) if gh else 0
            if gh and not gmon:                          # игру закрыли / свернули / вышли из полного экрана
                self._game_hwnd = gh = 0
            for hook in (self._fix_hook, self._shot_hook):
                if hook is not None:
                    hook.game_hwnd = gh
            blocked = False
            if gmon:
                pet_mon = _monitor_of(int(self.winId()))
                # игра на мониторе питомца, и человек не перешёл в другое окно на этом же мониторе
                # (если он работает на другом мониторе, игра всё равно остаётся на экране)
                blocked = pet_mon == gmon and (fg == gh or _monitor_of(fg) != gmon)
            if blocked:
                self._game_free_polls = 0
                if not self._game_block:
                    self._game_enter()
            elif self._game_block:
                self._game_free_polls += 1
                if self._game_free_polls >= GAME_RELEASE_POLLS:
                    self._game_leave()
            if not self._game_block:
                self._pet_watchdog()
        except Exception:  # noqa: BLE001
            import traceback
            _pose_log("ОШИБКА в _game_poll:\n" + traceback.format_exc())

    def _game_enter(self):
        """Игра запущена на мониторе питомца: всё глушим и прячем."""
        self._game_block = True
        self._game_free_polls = 0
        self._stop_all_sounds()
        self.sound_state = None
        self.dragging = False
        self.dancing = False
        self.dance_state = None
        self._dance_pending = False
        if self.transparency:                            # режим прозрачности слушает микрофон — выключаем
            self.transparency = False
            try:
                self._transp.stop()
                self._swarm.clear()
            except Exception:  # noqa: BLE001
                pass
        if self.translating:                             # режим переводчика тоже слушает микрофон
            self.translating = False
            try:
                self._translator.stop()
            except Exception:  # noqa: BLE001
                pass
        self._alert_token += 1
        self._alert_queue.clear()
        self._alert_busy = False
        self._dl_token += 1
        self._song_token += 1
        self._bubble_token += 1
        if self.mode_picker.isVisible():
            self._mode_picker_close()
        if self.sketch_panel.isVisible():
            self._sketch_close()
        if self.trim_open:
            self._trim_close()
        self._fix_hide()
        self._shot_prompt.hide()
        self._buffer_game_hidden = self.buffer_win.isVisible()
        for b in (self.bubble, self.timer_bubble, self.alert_bubble, self.dl_bubble,
                  self.song_bubble, self.fix_bubble, self.trim_panel, self.sketch_panel,
                  self.translate_win, self.mic_label, self.weather_overlay,
                  self.buffer_win):
            b.hide()
        if self.rope is not None:
            self.rope.stop()
        self._games_paused = [k for k in self._games if self._game_running(k)]
        self._games_stop_all()
        self._sync_screen_to_pet()         # питомец мог оказаться на другом мониторе — берём тот, где он стоит
        if (self.cfg.get("sit_on_fullscreen", True) and self.has_frames
                and self._has_pool(SIT_STATE)):
            self._sit_begin()          # есть кадры из папки sidit: не прячется, а садится на стульчик
        else:
            self.hide()

    def _sync_screen_to_pet(self):
        """Домашний монитор питомца = тот, на котором он стоит прямо сейчас."""
        try:
            scr = QApplication.screenAt(QPoint(int(self._foot_x()), int(self._feet_y()) - 5))
            if scr is None:
                return
            g = scr.geometry()
            if g.left() != int(self.screen_left) or g.top() != int(self.screen_top):
                self._adopt_screen(scr)
        except Exception:  # noqa: BLE001
            import traceback
            _pose_log("ОШИБКА в _sync_screen_to_pet:\n" + traceback.format_exc())

    def _normal_ground_now(self):
        """Обычный уровень земли (над панелью задач) на текущем мониторе питомца."""
        try:
            for scr in QApplication.screens():
                g = scr.geometry()
                if g.left() == int(self.screen_left) and g.top() == int(self.screen_top):
                    a = scr.availableGeometry()
                    return float(a.top() + a.height())
        except Exception:  # noqa: BLE001
            pass
        return self._ground_y_normal or self.ground_y

    def _sit_lift(self):
        """На сколько px у сидячей позы ноги выше линии пола холста. На столько опускаем питомца,
        чтобы ноги стояли на самом низу экрана, а стульчик — на полу."""
        pool = self.pools.get(SIT_STATE) or {}
        vals = pool.get("lift") or []
        if not vals:
            return 0.0
        return max(0.0, min(float(min(vals)), float(self.cfg["body_height"]) * 0.5))

    def _sit_begin(self):
        """Что-то открыто на весь экран (видео, игра): питомец идёт в угол экрана у самого низа и там
        садится на стульчик. Всё остальное (звуки, окошки, микрофон) уже выключено в _game_enter."""
        if not self._sit_mode:
            self._ground_y_normal = self.ground_y    # запоминаем обычную землю только один раз
        self._sit_mode = True
        self._sit_walking = True
        self.ground_y = self.screen_bottom + self._sit_lift()   # панель задач под полным экраном скрыта
        self._surfaces = None
        self.mouse_hover_stop = False
        margin = self.body_half_w + 2.0
        lo, hi = self.screen_left + margin, self.screen_right - margin
        self._sit_target_x = hi if self._foot_x() >= (lo + hi) / 2.0 else lo   # ближний угол
        if not self.falling:
            self._stop_climb()
            self._stop_look()
            self.tripping = False
            self.jumping = False
            self.jump_launched = False
            self.standing_up = False
            on_ground = self.current_surface is not None and self.current_surface[3] == "ground"
            if on_ground:
                self.current_surface = (self.screen_left, self.ground_y, self.screen_right, "ground")
                self.y = self._top_from_feet(self.ground_y)
                if self.current_state != "walk":
                    self._align_switch(self.current_state, self.frame_idx[self.current_state], "walk", 0)
                    self.frame_idx["walk"] = 0
                self._apply_position()
            else:
                self._start_fall(0.0)      # был на окне: спрыгивает на пол и идёт в угол
        self.anim_accum = 0.0
        self.show()
        self.raise_()

    def _sit_walk_step(self, dt):
        """Идёт к углу экрана; дошёл — садится."""
        fx = self._foot_x()
        target = self._sit_target_x
        speed = self._walk_speed()
        self._speed_cur = speed
        if abs(target - fx) <= max(2.0, speed * dt):
            self._set_foot_x(target)
            self._sit_arrive()
            return
        self.direction = 1 if target > fx else -1
        self._set_foot_x(fx + self.direction * speed * dt)

    def _sit_arrive(self):
        """Дошёл до угла: садится на стульчик лицом внутрь экрана."""
        self._sit_walking = False
        if self.current_state != SIT_STATE:
            self._align_switch(self.current_state, self.frame_idx.get(self.current_state, 0), SIT_STATE, 0)
        at_right = self._sit_target_x > (self.screen_left + self.screen_right) / 2.0
        self.direction = -1 if at_right else 1
        self._clamp_foot_to_screen()
        self.frame_idx[SIT_STATE] = 0
        self.anim_accum = 0.0
        self._apply_position()

    def _sit_end(self):
        """Полный экран закончился: встаёт со стульчика (анимация вставания, если она есть)."""
        was_walking = self._sit_walking
        self._sit_walking = False
        self._sit_mode = False
        self._ground_y_normal = self._normal_ground_now()
        self.ground_y = self._ground_y_normal
        self._surfaces = None
        self.falling = False
        self.vy = 0.0
        self.current_surface = (self.screen_left, self.ground_y, self.screen_right, "ground")
        self._clamp_foot_to_screen()
        self.y = self._top_from_feet(self.ground_y)
        src_state = "walk" if was_walking else SIT_STATE      # ещё шёл в угол — вставать не надо
        idx = self.frame_idx.get(src_state, 0)
        if self._has_pool("standup") and not was_walking:
            self._align_switch(SIT_STATE, idx, "standup", 0)
            self.standing_up = True
            self.frame_idx["standup"] = 0
        else:
            self._align_switch(src_state, idx, "walk", 0)
            self.frame_idx["walk"] = 0
        self.anim_accum = 0.0
        self._apply_position()

    def _game_leave(self):
        """Игру закрыли (или свернули): питомец возвращается туда же, где был."""
        self._game_block = False
        self._game_free_polls = 0
        self.last_time = time.perf_counter()
        try:
            if self._sit_mode:
                self._sit_end()
            else:
                self._surfaces = None
                self._clamp_foot_to_screen()
                if self._feet_y() > self.ground_y:
                    self.y = self._top_from_feet(self.ground_y)
                self._start_fall(0.0)
                self._apply_position()
        except Exception:  # noqa: BLE001
            import traceback
            _pose_log("ОШИБКА в _game_leave:\n" + traceback.format_exc())
            self._pet_recover()
        self._pet_show_again()
        try:
            paused, self._games_paused = self._games_paused, []
            for key in paused:
                self._game_start(key)
            if self._buffer_game_hidden and self.buffer_win.count():
                self.buffer_win.show()
            self._buffer_game_hidden = False
        except Exception:  # noqa: BLE001
            import traceback
            _pose_log("ОШИБКА при возврате окон после игры:\n" + traceback.format_exc())

    def _pet_show_again(self):
        """Питомец снова на экране и поверх всех окон."""
        try:
            self.show()
            self.raise_()
            force_topmost(int(self.winId()))
        except Exception:  # noqa: BLE001
            pass

    def _pet_recover(self):
        """Аварийно ставит питомца на землю его монитора: стоит, не падает, не сидит."""
        self._sit_mode = False
        self._sit_walking = False
        self._game_block = False
        self.ground_y = self._normal_ground_now()
        self._ground_y_normal = self.ground_y
        self._surfaces = None
        self.falling = False
        self.vy = 0.0
        self.vx = 0.0
        self.dragging = False
        self.standing_up = False
        self.current_surface = (self.screen_left, self.ground_y, self.screen_right, "ground")
        self._clamp_foot_to_screen()
        self.y = self._top_from_feet(self.ground_y)
        self._apply_position()
        self.last_time = time.perf_counter()

    def _pet_watchdog(self):
        """Если после полного экрана питомец пропал (спрятан, провалился за экран, вечно падает),
        быстро возвращает его на землю."""
        try:
            if not self.isVisible():
                self._pet_show_again()
            if self.dragging:
                self._fall_since = None
                return
            off = self._feet_y() > self.screen_bottom + 60 or self._feet_y() < self.screen_top - 400
            if self.falling and not self._sit_mode:
                if getattr(self, "_fall_since", None) is None:
                    self._fall_since = time.monotonic()
            else:
                self._fall_since = None
            stuck = (getattr(self, "_fall_since", None) is not None
                     and time.monotonic() - self._fall_since > 6.0)
            if off or stuck:
                _pose_log("питомец пропал или падал слишком долго — возвращён на землю")
                self._fall_since = None
                self._pet_recover()
                self._pet_show_again()
        except Exception:  # noqa: BLE001
            import traceback
            _pose_log("ОШИБКА в _pet_watchdog:\n" + traceback.format_exc())

    # ------------------------------------------------------------------ предсказания (мини-игры)
    def _game_running(self, key):
        proc = self._games.get(key)
        return proc is not None and proc.poll() is None

    def _games_write_volume(self):
        """Громкость помощника для мини-игр: game_host.py следит за этим файлом."""
        vol = max(0.0, min(1.0, float(self.cfg.get("sound_volume", 0.8))))
        if not self.cfg.get("sound_enabled", True):
            vol = 0.0
        try:
            with open(os.path.join(BASE_DIR, "game_volume.txt"), "w", encoding="utf-8") as f:
                f.write("%.3f" % vol)
        except OSError as exc:
            _pose_log("громкость мини-игр: " + repr(exc))

    def _games_write_lang(self):
        """Язык программы для мини-игр (карты предсказаний читают его при запуске)."""
        try:
            with open(os.path.join(BASE_DIR, "game_lang.txt"), "w", encoding="utf-8") as f:
                f.write(i18n.UI_LANG)
        except OSError as exc:
            _pose_log("язык мини-игр: " + repr(exc))

    def _game_prepare(self):
        """Запускает заготовку (Python + PyQt6), которая ждёт, какую игру открыть."""
        if self._game_spare is not None and self._game_spare.poll() is None:
            return self._game_spare
        host = os.path.join(BASE_DIR, "game_host.py")
        if not os.path.isfile(host):
            self._game_spare = None
            return None
        exe = sys.executable
        pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if IS_WINDOWS and os.path.isfile(pythonw):
            exe = pythonw                                  # без чёрного окна консоли
        try:
            self._game_spare = subprocess.Popen(
                [exe, host], cwd=BASE_DIR, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=0x08000000 if IS_WINDOWS else 0)
        except Exception as exc:  # noqa: BLE001
            _pose_log("заготовка мини-игры: " + repr(exc))
            self._game_spare = None
        return self._game_spare

    def _game_start(self, key):
        """Открывает мини-игру отдельным процессом: питомец при этом не зависает."""
        title, folder, script = next(g[1:] for g in PREDICTION_GAMES if g[0] == key)
        path = os.path.join(BASE_DIR, folder, script)
        if not os.path.isfile(path):
            self._game_error(title, "нет файла " + path)
            return
        self._games_write_volume()
        self._games_write_lang()
        proc = self._game_prepare()
        if proc is None:
            self._game_error(title, "нет файла game_host.py рядом с main.py")
            return
        self._game_spare = None
        task = {"script": path, "volume": os.path.join(BASE_DIR, "game_volume.txt"),
                "log": os.path.join(BASE_DIR, "game_%s_log.txt" % key)}
        try:
            proc.stdin.write((json.dumps(task) + "\n").encode("utf-8"))
            proc.stdin.close()
        except OSError as exc:
            self._game_error(title, repr(exc))
            return
        self._games[key] = proc
        GAME_PIDS.add(proc.pid)
        QTimer.singleShot(2500, lambda: self._game_check(key, title, proc))

    def _game_check(self, key, title, proc):
        """Игра сразу упала с ошибкой — сообщаем (подробности в game_..._log.txt)."""
        if self._games.get(key) is proc and proc.poll() not in (None, 0):
            self._game_error(title, "ошибка запуска, смотри game_%s_log.txt" % key)

    def _game_error(self, title, reason):
        _pose_log("мини-игра «%s»: %s" % (title, reason))
        self._dl_token += 1
        token = self._dl_token
        self.dl_bubble.set_text(T("Не удалось запустить:\n{}", T(title)),
                                QColor(255, 255, 255), QColor(180, 40, 40, 245))
        self._place_dl_bubble()
        self.dl_bubble.show()
        QTimer.singleShot(5000, lambda: self._hide_dl(token))

    def _game_stop(self, key):
        proc = self._games.pop(key, None)
        if proc is None:
            return
        GAME_PIDS.discard(proc.pid)
        if proc.poll() is not None:
            return
        try:
            if IS_WINDOWS:        # вместе со всеми дочерними процессами
                subprocess.Popen(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=0x08000000)
            else:
                proc.terminate()
        except Exception as exc:  # noqa: BLE001
            _pose_log("закрытие мини-игры: " + repr(exc))

    def _games_stop_all(self):
        for key in list(self._games):
            self._game_stop(key)

    def _games_quit(self):
        """Выход из помощника: закрыть игры и неиспользованную заготовку."""
        self._games_stop_all()
        spare, self._game_spare = self._game_spare, None
        if spare is not None and spare.poll() is None:
            try:
                spare.stdin.close()          # пустая команда — заготовка сама завершится
            except OSError:
                pass

    def _game_toggle(self, key):
        if self._game_running(key):
            self._game_stop(key)
        else:
            self._game_start(key)
