import math
import os
import threading
import time
from PyQt6.QtGui import QColor
from PyQt6.QtCore import QTimer, QUrl
from .weather import (
    ALARM_DEFAULT_CITY,
    WeatherOverlay,
    _WeatherSignal,
    _alarm_log,
    alarm_city_name,
    fetch_weather,
    weather_contact_ok,
)
from .config import BASE_DIR, HAVE_AUDIO, STUB_SONG, STUB_WEATHER, save_config
from .menu_style import MENU_SOUND_NAME
from .i18n import T
from .sensors import (
    _CPU_NAMES,
    _DOWNLOAD_TEMP_EXTS,
    _downloads_dir,
    _monitor,
    _pick,
    read_gpu_temp,
)
from .sprites import find_sound_except, find_sound_named
from .config import HAVE_AUDIO

if HAVE_AUDIO:
    from .config import QAudioOutput, QMediaPlayer


class PetAlertsMixin:
    @staticmethod
    def _fmt_time(seconds):
        total = int(math.ceil(max(0.0, seconds)))
        return f"{total // 60:02d}:{total % 60:02d}"

    def _start_timer(self, minutes):
        now = time.monotonic()
        self._timer_blink_token += 1  # прерываем мигание старого таймера, если оно шло
        self._stop_timer_sound()
        self._timer_end = now + minutes * 60.0
        self._timer_preview_until = now + self._TIMER_PREVIEW
        self._timer_ticker.start()
        self._timer_update()

    def _cancel_timer(self):
        self._timer_end = None
        self._timer_blink_token += 1
        self._timer_ticker.stop()
        self._stop_timer_sound()
        self.timer_bubble.hide()

    def _timer_update(self):
        if self._timer_end is None:
            self._timer_ticker.stop()
            return
        now = time.monotonic()
        left = self._timer_end - now
        if left <= 0:
            self._timer_end = None
            self._timer_ticker.stop()
            self._timer_finish()
            return
        if now < self._timer_preview_until and not self._game_block:
            self.timer_bubble.set_text(T("Таймер: {}", self._fmt_time(left)), QColor(40, 110, 200))
            self._place_timer_bubble()
            if not self.timer_bubble.isVisible():
                self.timer_bubble.show()
        elif self.timer_bubble.isVisible():
            self.timer_bubble.hide()

    def _timer_finish(self):
        """Время вышло: окошко пару раз мигает красным и исчезает."""
        self._timer_blink_token += 1
        token = self._timer_blink_token
        self.timer_bubble.set_text(T("Время вышло!"), QColor(255, 255, 255), QColor(220, 40, 40, 245))
        self._play_timer_sound()

        def step(n):
            if token != self._timer_blink_token:
                return
            if n >= 2 * self._TIMER_BLINKS:
                self.timer_bubble.hide()
                return
            if n % 2 == 0:
                if not self._game_block:
                    self._place_timer_bubble()
                    self.timer_bubble.show()
                QTimer.singleShot(450, lambda: step(n + 1))
            else:
                self.timer_bubble.hide()
                QTimer.singleShot(280, lambda: step(n + 1))

        step(0)

    def _play_file(self, key, path):
        """Играет аудиофайл один раз. Отдельный плеер на каждое назначение (key).
        Перед стартом глушит вообще любой другой звук питомца (таймер, докачало,
        misli и обычные звуки действий никогда не играют вдвоём)."""
        if not HAVE_AUDIO or not path:
            return
        if self._game_block and key != "timer":
            return   # во время игры молчит (кроме таймера, который засекли сами)
        try:
            self._stop_all_sounds()
            players = self.__dict__.setdefault("_file_players", {})
            entry = players.get(key)
            if entry is None:
                out = QAudioOutput(self)
                player = QMediaPlayer(self)
                player.setAudioOutput(out)
                player.setLoops(QMediaPlayer.Loops.Once)
                entry = players[key] = {"player": player, "out": out, "path": None}
            entry["out"].setVolume(max(0.0, min(1.0, float(self.cfg.get("sound_volume", 0.8)))))
            if entry["path"] != path:
                entry["player"].setSource(QUrl.fromLocalFile(path))
                entry["path"] = path
            entry["player"].stop()
            entry["player"].setPosition(0)
            entry["player"].play()
        except Exception:  # noqa: BLE001
            pass

    def _play_timer_sound(self):
        """Звук таймера: первый аудиофайл из папки sound (кроме звука загрузки).
        Файл можно добавить или заменить, не перезапуская питомца."""
        folder = os.path.join(BASE_DIR, self.TIMER_SOUND_DIR)
        self._play_file("timer", find_sound_except(folder, (self.DOWNLOAD_SOUND_NAME, MENU_SOUND_NAME)))

    def _stop_timer_sound(self):
        entry = self.__dict__.get("_file_players", {}).get("timer")
        if entry:
            try:
                entry["player"].stop()
            except Exception:  # noqa: BLE001
                pass

    def _play_download_sound(self):
        """Звук загрузки: файл «докачало» (любого формата) из папки sound."""
        folder = os.path.join(BASE_DIR, self.TIMER_SOUND_DIR)
        self._play_file("download", find_sound_named(folder, self.DOWNLOAD_SOUND_NAME))

    def _overheat_loop(self):
        """Фоновый поток: раз в 10 секунд смотрит температуру. Сам ничего не
        рисует — только сообщает окну питомца, если пора бить тревогу."""
        time.sleep(8.0)  # даём питомцу и датчикам спокойно запуститься
        while True:
            try:
                if self.cfg.get("overheat_enabled", True):
                    cpu = gpu = None
                    snap = _monitor.snapshot(wait=0.1)
                    if snap is not None:
                        sensors = [x for x in snap["s"] if "cpu" in x[1]]
                        if sensors:
                            cpu = _pick(sensors, _CPU_NAMES)
                    gpu = read_gpu_temp()[0]
                    if cpu is not None and cpu >= float(self.cfg.get("overheat_cpu", 90.0)):
                        self._alert_signal.fire.emit("cpu", float(cpu))
                    if gpu is not None and gpu >= float(self.cfg.get("overheat_gpu", 80.0)):
                        self._alert_signal.fire.emit("gpu", float(gpu))
            except Exception:  # noqa: BLE001
                pass
            time.sleep(10.0)

    def _on_overheat(self, kind, value):
        if self._game_block:
            return
        now = time.monotonic()
        repeat = float(self.cfg.get("overheat_repeat", 60.0))
        last = self._alert_last.get(kind)
        if last is not None and now - last < repeat:
            return
        if any(k == kind for k, _ in self._alert_queue):
            return
        self._alert_last[kind] = now
        self._alert_queue.append((kind, value))
        if not self._alert_busy:
            self._next_alert()

    def _next_alert(self):
        if not self._alert_queue:
            self._alert_busy = False
            return
        self._alert_busy = True
        kind, value = self._alert_queue.pop(0)
        self._alert_token += 1
        token = self._alert_token
        self.alert_bubble.set_text(
            T("Брат, {} перегревается\n{:.0f}°C", T(self._ALERT_NAMES.get(kind, kind)), value),
            QColor(255, 255, 255), QColor(220, 40, 40, 245))
        end = time.monotonic() + max(1.0, float(self.cfg.get("overheat_seconds", 5.0)))

        def step(on):
            if token != self._alert_token:
                return
            if time.monotonic() >= end:
                self.alert_bubble.hide()
                self._next_alert()
                return
            if on and not self._game_block:
                self._place_alert_bubble()
                self.alert_bubble.show()
                QTimer.singleShot(450, lambda: step(False))
            else:
                self.alert_bubble.hide()
                QTimer.singleShot(280, lambda: step(True))

        step(True)

    def _place_alert_bubble(self):
        """Над головой, выше окошек температуры и таймера (если они показаны)."""
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05 - self._mic_offset()
        bx = self._foot_x() - self.alert_bubble.width() / 2.0
        by = head_y - self.alert_bubble.height()
        for other in (self.bubble, self.timer_bubble):
            if other.isVisible():
                by -= other.height() + 4
        bx = max(self.screen_left, min(self.screen_right - self.alert_bubble.width(), bx))
        by = max(self.screen_top, by)
        self.alert_bubble.move(int(round(bx)), int(round(by)))

    # ------------------------------------------------- погода при запуске
    def _weather_init(self):
        self.weather_overlay = WeatherOverlay()
        self._weather_signal = _WeatherSignal()
        self._weather_signal.ready.connect(self._on_weather)
        self._weather_signal.failed.connect(self._on_weather_failed)
        self._weather_tries = 0
        if self.cfg.get("weather_greet", True):
            QTimer.singleShot(3500, self._weather_start)     # даём питомцу появиться

    def _weather_start(self, manual=False):
        """Берёт город из настроек тревоги и в фоне спрашивает погоду."""
        if self._game_block:
            if not manual and self._weather_tries < 30:        # игра на весь экран — подождать
                self._weather_tries += 1
                QTimer.singleShot(10000, self._weather_start)
            return
        if STUB_WEATHER or not weather_contact_ok():
            if manual:
                self._stub("погода")
            else:    # при запуске один раз показываем, какие фоновые функции убраны
                names = ["погода"] + (["распознавание музыки"] if STUB_SONG else [])
                self._stub(", ".join(T(n) for n in names), 6.0)
            return
        city = str(self.cfg.get("air_city", ALARM_DEFAULT_CITY))

        def work():
            for attempt in range(3):                           # сеть после включения ПК бывает не сразу
                try:
                    kind, temp = fetch_weather(city)
                    self._weather_signal.ready.emit(kind, temp)
                    return
                except Exception as exc:
                    _alarm_log("weather: %r" % (exc,))
                    if attempt < 2:
                        time.sleep(8.0)
            if manual:                                         # нажали кнопку, а погоды нет — сказать об этом
                self._weather_signal.failed.emit()
        threading.Thread(target=work, daemon=True).start()

    def _on_weather_failed(self):
        try:
            self._show_song_bubble(T("сейчас: нет связи с сервером"), QColor(90, 90, 110, 240), 4.0)
        except Exception:  # noqa: BLE001
            pass

    def _on_weather(self, kind, temp):
        if self._game_block:
            return
        self.weather_overlay.play(kind, temp)
        self._place_weather()

    def _place_weather(self):
        """Над головой; выше облачек и картинки тревоги, если они есть."""
        w = self.weather_overlay
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05 - self._mic_offset()
        bx = self._foot_x() - w.width() / 2.0
        by = head_y - w.height()
        tops = [o.y() for o in (self.bubble, self.timer_bubble, self.alert_bubble, self.dl_bubble,
                                self.song_bubble, self.fix_bubble) if o.isVisible()]
        if tops:
            by = min(by, min(tops) - w.height() - 2)
        bx = max(self.screen_left, min(self.screen_right - w.width(), bx))
        by = max(self.screen_top, by)
        w.move(int(round(bx)), int(round(by)))

    def _toggle_weather_greet(self):
        self.cfg["weather_greet"] = not self.cfg.get("weather_greet", True)
        save_config(self.cfg)

    # ------------------------------------------------- воздушная тревога (Киев)
    def _set_air_city(self, city_key):
        """Выбор города (или целой области) для погоды."""
        if str(self.cfg.get("air_city", ALARM_DEFAULT_CITY)) == city_key:
            return
        self.cfg["air_city"] = city_key
        save_config(self.cfg)
        self._show_song_bubble(T("📍 Мой город: {}", alarm_city_name(city_key)),
                               QColor(90, 90, 110, 240), 3.0)

    # ---------------------------------------------------------------- загрузки
    def _download_loop(self):
        """Фоновый поток: раз в секунду смотрит папку «Загрузки». Файл считается
        докачанным, когда у него настоящее имя (не .crdownload, .part и т.п.)
        и размер перестал меняться."""
        time.sleep(3.0)
        folder = _downloads_dir()
        known = None   # файлы, которые уже были (их не считаем)
        pending = {}   # новый файл -> (размер, сколько раз подряд размер не менялся)
        while True:
            try:
                if self.cfg.get("download_watch", True) and os.path.isdir(folder):
                    current = {}
                    with os.scandir(folder) as it:
                        for entry in it:
                            try:
                                if entry.is_file():
                                    current[entry.name] = entry.stat().st_size
                            except OSError:
                                continue
                    if known is None:
                        known = set(current)
                    else:
                        finished = []
                        for name, size in current.items():
                            low = name.lower()
                            if (name in known or name.startswith(".") or name.startswith("~$")
                                    or low == "desktop.ini" or low.endswith(_DOWNLOAD_TEMP_EXTS)):
                                continue
                            prev = pending.get(name)
                            stable = prev[1] + 1 if (prev and prev[0] == size and size > 0) else 0
                            pending[name] = (size, stable)
                            if stable >= 1:
                                finished.append(name)
                        for name in finished:
                            known.add(name)
                            pending.pop(name, None)
                        for name in list(pending):
                            if name not in current:
                                pending.pop(name)
                        known = {n for n in known if n in current}
                        if finished:
                            self._dl_signal.done.emit(finished[0], len(finished))
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1.0)

    def _on_download(self, name, count):
        if self._game_block:
            return
        if count > 1:
            text = T("Братан, там скачалось файлов: {}", count)
        else:
            short = name if len(name) <= 38 else name[:35] + "…"
            text = T("Братан, там что-то скачалось\n{}", short)
        self._dl_token += 1
        token = self._dl_token
        self.dl_bubble.set_text(text, QColor(255, 255, 255), QColor(30, 150, 60, 245))
        self._place_dl_bubble()
        self.dl_bubble.show()
        self._play_download_sound()
        ms = int(max(1.0, float(self.cfg.get("download_seconds", 5.0))) * 1000)
        QTimer.singleShot(ms, lambda: self._hide_dl(token))

    def _hide_dl(self, token):
        if token == self._dl_token:
            self.dl_bubble.hide()

    def _place_dl_bubble(self):
        """Над головой, выше всех остальных окошек."""
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05 - self._mic_offset()
        bx = self._foot_x() - self.dl_bubble.width() / 2.0
        by = head_y - self.dl_bubble.height()
        for other in (self.bubble, self.timer_bubble, self.alert_bubble):
            if other.isVisible():
                by -= other.height() + 4
        bx = max(self.screen_left, min(self.screen_right - self.dl_bubble.width(), bx))
        by = max(self.screen_top, by)
        self.dl_bubble.move(int(round(bx)), int(round(by)))

    def _place_timer_bubble(self):
        """Окошко таймера над головой (выше окошка с температурой, если оно показано)."""
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05 - self._mic_offset()
        bx = self._foot_x() - self.timer_bubble.width() / 2.0
        by = head_y - self.timer_bubble.height()
        if self.bubble.isVisible():
            by -= self.bubble.height() + 4
        bx = max(self.screen_left, min(self.screen_right - self.timer_bubble.width(), bx))
        by = max(self.screen_top, by)
        self.timer_bubble.move(int(round(bx)), int(round(by)))
