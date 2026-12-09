import random
import threading
import time
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QMenu
from PyQt6.QtCore import QPoint, QTimer
from .config import DANCE_STATES, HAVE_AUDIO, STUB_SONG, STUB_SPEECH, save_config
from .cards import StickerSwarm
from .transparency import (
    PEREVOD_STATE,
    TRANSLATE_LANGS,
    TRANSLATE_LANG_BY_CODE,
    TRANSP_STATE,
    TranspListener,
    _TranspSignal,
    _transp_log,
)
from .bubbles import SongBubble
from .song import SongListener, _SongSignal
from .i18n import T
from .voice import TranslateListener, _TranslateSignal
from .typo_windows import TranslateWindow
from .winhooks import _CtrlSpaceHotkey, _HotkeySignal
from .sensors import read_cpu_temp, read_gpu_temp
from .weather import temp_color
from .config import HAVE_AUDIO

if HAVE_AUDIO:
    from .config import QMediaPlayer


class PetListeningMixin:
    # ------------------------------------------------- музыка и танцы
    def _song_init(self):
        """Окошко «О, это же ...» и слушатель музыки. Выключить: song_detect = false."""
        self.song_bubble = SongBubble()
        self._song_token = 0
        self._own_sound_busy_flag = False
        self._song_signal = _SongSignal()
        self._song_signal.found.connect(self._on_song)
        self._song_signal.notice.connect(self._on_song_notice)
        # фоновый поток не должен трогать Qt, поэтому "играет ли питомец сам" узнаём
        # здесь, в главном потоке, и кладём в обычную переменную
        self._own_timer = QTimer(self)
        self._own_timer.setInterval(150)
        self._own_timer.timeout.connect(self._poll_own_sound)
        self._own_timer.start()
        self._song = SongListener(self.cfg, self._song_signal, lambda: self._own_sound_busy_flag)
        if self.cfg.get("song_detect", True) and not STUB_SONG:
            self._song.start()

    def _poll_own_sound(self):
        """Играет ли сейчас какой-то собственный звук питомца (мысли, таймер, «докачало»,
        предпрослушка, шаги/лазание...). Его нельзя принимать за музыку — иначе собственный
        звук шагов при ходьбе/лазании может быть принят слушателем музыки за внешний звук
        и питомец начнёт «танцевать без музыки» (ложное срабатывание быстрого старта танца)."""
        busy = False
        if HAVE_AUDIO:
            try:
                playing = QMediaPlayer.PlaybackState.PlayingState
                for st, snd in self.sounds.items():
                    if snd.effect is not None:
                        busy = busy or snd.effect.isPlaying()
                    elif snd.player is not None:
                        busy = busy or snd.player.playbackState() == playing
                for entry in self.__dict__.get("_file_players", {}).values():
                    busy = busy or entry["player"].playbackState() == playing
                if self._trim_preview_player is not None:
                    busy = busy or self._trim_preview_player.playbackState() == playing
            except Exception:  # noqa: BLE001
                pass
        self._own_sound_busy_flag = bool(busy)

    def _show_song_bubble(self, text, fill, seconds):
        if self._game_block:
            return
        self._song_token += 1
        token = self._song_token
        self.song_bubble.set_text(text, QColor(255, 255, 255), fill)
        self._place_song_bubble()
        self.song_bubble.show()
        QTimer.singleShot(int(max(1.0, float(seconds)) * 1000), lambda: self._hide_song(token))

    def _hide_song(self, token):
        if token != self._song_token:
            return
        self.song_bubble.hide()

    # ------------------------------------------------ надпись «Работает микрофон»
    def _mic_active(self):
        """Режим прозрачности / переводчика включён и действительно слушает микрофон."""
        if self._game_block:
            return False
        if self.transparency and self.cfg.get("transparency_mic", True):
            return True
        if self.translating and self.cfg.get("translate_mic", True):
            return True
        return False

    def _mic_offset(self):
        """Сколько места над головой занимает надпись (остальные окошки стоят выше неё)."""
        lab = getattr(self, "mic_label", None)
        return (lab.height() + 2) if lab is not None and lab.isVisible() else 0

    def _update_mic_label(self):
        """Показывает/прячет красную надпись и держит её над головой."""
        lab = self.mic_label
        if not self._mic_active():
            if lab.isVisible():
                lab.hide()
            return
        text = T("Работает микрофон")
        if lab.text != text:
            lab.set_text(text)
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05
        bx = self._foot_x() - lab.width() / 2.0
        by = head_y - lab.height()
        bx = max(self.screen_left, min(self.screen_right - lab.width(), bx))
        by = max(self.screen_top, by)
        lab.move(int(round(bx)), int(round(by)))
        if not lab.isVisible():
            lab.show()
            lab.raise_()

    def _place_song_bubble(self):
        """Над головой, выше окошек температуры, таймера, перегрева и загрузки."""
        b = self.song_bubble
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05 - self._mic_offset()
        bx = self._foot_x() - b.width() / 2.0
        by = head_y - b.height()
        for other in (self.bubble, self.timer_bubble, self.alert_bubble, self.dl_bubble):
            if other.isVisible():
                by -= other.height() + 4
        bx = max(self.screen_left, min(self.screen_right - b.width(), bx))
        by = max(self.screen_top, by)
        b.move(int(round(bx)), int(round(by)))

    def _on_song_notice(self, text):
        self._show_song_bubble(text, QColor(200, 60, 60, 245), 10.0)

    def _on_song(self, title, artist):
        """Трек узнан: «О, это же» + название и исполнитель, и питомец начинает танцевать."""
        if not self.cfg.get("song_detect", True) or self._game_block:
            return

        def cut(s, n):
            return s if len(s) <= n else s[:n - 1] + "…"

        lines = [T("О, это же"), cut(title, 40)]
        if artist:
            lines.append(cut(artist, 40))
        self._show_song_bubble("\n".join(lines), QColor(120, 70, 200, 245),
                               float(self.cfg.get("song_bubble_seconds", 8.0)))
        self._request_dance()

    def _dance_blocked(self):
        """Только ~45 с после сирены/отбоя (звук самой тревоги) не танцуем; сама тревога может
        длиться часами — музыка в это время должна работать как обычно."""
        return time.monotonic() < self._dance_block_until

    def _request_dance(self):
        if self.transparency or self._dance_blocked() or not self._song.is_playing():
            return   # в режиме прозрачности / при сирене / в тишине — не танцуем
        if not any(self._has_pool(st) for st in DANCE_STATES):
            return   # папки dance нет или в ней нет кадров — только окошко
        if self.dancing:
            self.dance_started = time.monotonic()   # сменился трек — танцуем дальше
            return
        # начнёт, как только будет стоять на твёрдом (не лезет, не падает, не спотыкается)
        self._dance_pending = True
        self._dance_pending_until = time.monotonic() + 20.0

    def _pick_dance_state(self, avoid=None):
        options = [st for st in DANCE_STATES if self._has_pool(st)]
        if len(options) > 1 and avoid in options:
            options.remove(avoid)
        return random.choice(options) if options else None

    def _dance_stop_now(self):
        """Сразу закончить танец (музыка стихла или началась тревога)."""
        old = self.dance_state
        self.dancing = False
        self._dance_session = False
        self._dance_pending = False
        self.dance_state = None
        if old:
            try:
                self._align_switch(old, self.frame_idx[old], "walk", 0)
            except Exception:  # noqa: BLE001
                pass
            self.frame_idx["walk"] = 0

    def _begin_dance(self):
        self._dance_pending = False
        if not self._song.is_playing() or self._dance_blocked():
            self._dance_session = False
            return                      # тишина — танцевать не из-за чего
        st = self._pick_dance_state()
        if st is None:
            return
        # фигура остаётся на месте, без бокового скачка
        self._align_switch(self.current_state, self.frame_idx[self.current_state], st, 0)
        self.dancing = True
        self._dance_session = True
        self.dance_state = st
        self.dance_started = time.monotonic()
        self.frame_idx[st] = 0
        self.anim_accum = 0.0

    def _dance_should_continue(self):
        """Танцует, пока играет музыка; стихла — доигрывает текущий танец и идёт дальше."""
        return self._song.is_playing() and not self._dance_blocked()

    def _dance_clip_done(self):
        """Один танец дотанцован: если музыка ещё играет — берём следующий (случайный),
        иначе встаём и идём дальше."""
        old = self.dance_state
        if self._dance_should_continue():
            nxt = self._pick_dance_state(avoid=old) or old
            self._align_switch(old, self.frame_idx[old], nxt, 0)
            self.dance_state = nxt
            self.frame_idx[nxt] = 0
            return
        self.dancing = False
        self._dance_session = False      # музыка закончилась — танец окончен
        self.dance_state = None
        self._align_switch(old, self.frame_idx[old], "walk", 0)
        self.frame_idx["walk"] = 0

    # ------------------------------------------------- режим прозрачности
    def _transp_init(self):
        self._transp_signal = _TranspSignal()
        self._transp_signal.card.connect(self._on_transp_card)
        self._transp_signal.notice.connect(self._on_transp_notice)
        self._transp = TranspListener(self.cfg, self._transp_signal,
                                      lambda: self._own_sound_busy_flag)
        self._swarm = StickerSwarm(
            self._transp_anchor,
            lambda: (self.screen_left, self.screen_top, self.screen_right, self.screen_bottom),
            max(1, int(self.cfg.get("transparency_max_stickers", 5))))
        self._hotkey_signal = _HotkeySignal()
        self._hotkey_signal.fired.connect(self._toggle_transparency)
        self._hotkey = _CtrlSpaceHotkey(self._hotkey_signal)
        self._hotkey.start()

    def _transp_anchor(self):
        body = float(self.cfg["body_height"])
        return self._foot_x(), self._feet_y() - body * 0.5, body

    def _toggle_transparency(self):
        if self._game_block:
            return
        if self.transparency:
            self.transparency = False
            self._transp.stop()
            self._swarm.clear()       # стикеры улетают, открытые окна остаются
            if self.current_state == TRANSP_STATE:
                self._align_switch(TRANSP_STATE, self.frame_idx[TRANSP_STATE], "walk", 0)
                self.frame_idx["walk"] = 0
            self._update_mic_label()
            self._show_song_bubble(T("Режим прозрачности выключен"), QColor(90, 90, 110, 240), 3.0)
            return
        if self.translating:            # оба режима слушают звук — одновременно не включаем
            self._toggle_translate()
        self.dancing = False
        self.dance_state = None
        self._dance_pending = False
        self.transparency = True
        if self._has_pool(TRANSP_STATE):
            if not (self.climbing or self.falling or self.jumping or self.dragging):
                self._align_switch(self.current_state, self.frame_idx[self.current_state],
                                   TRANSP_STATE, 0)
            self.frame_idx[TRANSP_STATE] = 0
            self.anim_accum = 0.0
        else:
            _transp_log("папки prozrachnost с кадрами нет — сажать не во что")
        self._update_mic_label()
        self._show_song_bubble(T("Режим прозрачности…"), QColor(90, 90, 110, 240), 3.0)
        self._transp.start()

    def _on_transp_card(self, title, short, detail, url):
        if self.transparency:
            self._swarm.add(title, short, detail, url)

    def _on_transp_notice(self, text):
        self._show_song_bubble(text, QColor(90, 90, 110, 240), 5.0)

    # ------------------------------------------------------------ режим переводчика
    def _translate_init(self):
        """Окошко-переводчик (как Google Translate): слушает микрофон и звук системы,
        распознаёт речь на одном языке и сразу переводит на другой. Выключить/включить —
        пункт «Режим переводчик» в меню по ПКМ."""
        self._translate_signal = _TranslateSignal()
        self._translate_signal.result.connect(self._on_translate_result)
        self._translate_signal.notice.connect(self._on_translate_notice)
        self._translator = TranslateListener(self.cfg, self._translate_signal,
                                             lambda: self._own_sound_busy_flag)
        self.translate_win = TranslateWindow()
        self.translate_win.close_clicked.connect(self._toggle_translate)
        self.translate_win.swap_clicked.connect(self._translate_swap)
        self.translate_win.lang_clicked.connect(self._translate_pick_lang)
        self._update_translate_labels()

    def _update_translate_labels(self):
        f = TRANSLATE_LANG_BY_CODE.get(self.cfg.get("translate_from", "ru"),
                                       ("RU", "Русский", "ru-RU"))
        t = TRANSLATE_LANG_BY_CODE.get(self.cfg.get("translate_to", "en"),
                                       ("EN", "English", "en-US"))
        self.translate_win.set_langs(f[1], t[1])

    def _translate_swap(self):
        cfg = self.cfg
        cfg["translate_from"], cfg["translate_to"] = (
            cfg.get("translate_to", "en"), cfg.get("translate_from", "ru"))
        save_config(cfg)
        self._update_translate_labels()
        self.translate_win.set_text(T("Слушаю…"), listening=True)
        if self.translating:
            self._translator.set_langs(cfg["translate_from"], cfg["translate_to"])

    def _translate_pick_lang(self, which):
        """Клик по языку сверху окошка: список языков для «с» или «на»."""
        menu = QMenu(self.translate_win)
        menu.setStyleSheet(
            "QMenu { background: #ffffff; border: 1px solid #d0d0da; padding: 4px; font: 9.5pt 'Segoe UI'; }"
            "QMenu::item { padding: 5px 20px 5px 20px; color: #28283a; border-radius: 4px; }"
            "QMenu::item:selected { background: #e6eefc; }")
        key = "translate_from" if which == "from" else "translate_to"
        cur = self.cfg.get(key)
        for code, _short, name, _speech in TRANSLATE_LANGS:
            a = menu.addAction(name)
            a.setCheckable(True)
            a.setChecked(code == cur)
            a.triggered.connect(lambda _=False, c=code, w=which: self._translate_set_lang(w, c))
        anchor = self.translate_win._from_r if which == "from" else self.translate_win._to_r
        menu.exec(self.translate_win.mapToGlobal(anchor.bottomLeft().toPoint() + QPoint(0, 6)))

    def _translate_set_lang(self, which, code):
        key = "translate_from" if which == "from" else "translate_to"
        other_key = "translate_to" if which == "from" else "translate_from"
        if self.cfg.get(other_key) == code:
            self.cfg[other_key] = self.cfg.get(key)   # выбрали тот же — меняем местами
        self.cfg[key] = code
        save_config(self.cfg)
        self._update_translate_labels()
        self.translate_win.set_text(T("Слушаю…"), listening=True)
        if self.translating:
            self._translator.set_langs(self.cfg.get("translate_from", "ru"),
                                       self.cfg.get("translate_to", "en"))

    def _on_translate_result(self, original, translated):
        if not self.translating or self._game_block:
            return
        self.translate_win.set_text(translated)
        self._place_translate_window()

    def _on_translate_notice(self, text):
        self._show_song_bubble(text, QColor(200, 60, 60, 245), 8.0)

    def _toggle_translate(self):
        if self._game_block:
            return
        if STUB_SPEECH and not self.translating:
            self._stub("режим переводчика")
            return
        if self.translating:
            self.translating = False
            self._translator.stop()
            self.translate_win.hide()
            if self.current_state == PEREVOD_STATE:
                self._align_switch(PEREVOD_STATE, self.frame_idx[PEREVOD_STATE], "walk", 0)
                self.frame_idx["walk"] = 0
            self._update_mic_label()
            self._show_song_bubble(T("Режим переводчика выключен"), QColor(90, 90, 110, 240), 3.0)
            return
        if self.transparency:           # оба режима слушают звук — одновременно не включаем
            self._toggle_transparency()
        self.dancing = False
        self.dance_state = None
        self._dance_pending = False
        self.translating = True
        if self._has_pool(PEREVOD_STATE):
            if not (self.climbing or self.falling or self.jumping or self.dragging):
                self._align_switch(self.current_state, self.frame_idx[self.current_state],
                                   PEREVOD_STATE, 0)
            self.frame_idx[PEREVOD_STATE] = 0
            self.anim_accum = 0.0
        else:
            _transp_log("папки perevod с кадрами нет — сажать не во что")
        self._update_translate_labels()
        self.translate_win.set_text(T("Слушаю…"), listening=True)
        self._update_mic_label()
        self._place_translate_window()
        self.translate_win.show()
        self._translator.start(self.cfg.get("translate_from", "ru"), self.cfg.get("translate_to", "en"))

    def _place_translate_window(self):
        """Над головой питомца, выше остальных окошек (кроме тех, что уже сверху)."""
        b = self.translate_win
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05 - self._mic_offset()
        bx = self._foot_x() - b.width() / 2.0
        by = head_y - b.height()
        for other in (self.bubble, self.timer_bubble, self.alert_bubble, self.dl_bubble,
                      self.song_bubble):
            if other.isVisible():
                by -= other.height() + 4
        bx = max(self.screen_left, min(self.screen_right - b.width(), bx))
        by = max(self.screen_top, by)
        b.move(int(round(bx)), int(round(by)))

    def _ask_temp(self, kind):
        """Узнаёт температуру в фоне (чтобы питомец не замирал)."""
        if self._temp_busy:
            return
        self._temp_busy = True
        self._bubble_token += 1
        self.bubble.set_text(f"{T(self._TEMP_LABELS[kind])}: …", temp_color(None))
        self._place_bubble()
        self.bubble.show()

        def work():
            try:
                value, hint = (read_cpu_temp if kind == "cpu" else read_gpu_temp)()
            except Exception as exc:  # noqa: BLE001
                value, hint = None, T("ошибка: {}", exc)
            self._temp_signal.done.emit(kind, value, hint)

        threading.Thread(target=work, daemon=True).start()

    def _on_temp_ready(self, kind, value, hint):
        self._temp_busy = False
        label = T(self._TEMP_LABELS.get(kind, kind))
        if value is None:
            text = T("{}: нет данных", label)
            if hint:
                text += f"\n({hint})"
        else:
            text = f"{label}: {value:.0f}°C"
            if hint:
                text += f"\n{hint}"
        self.bubble.set_text(text, temp_color(value))
        self._place_bubble()
        self.bubble.show()
        self._bubble_token += 1
        token = self._bubble_token
        ms = int(max(1.0, float(self.cfg.get("temp_show_seconds", 4.0))) * 1000)
        QTimer.singleShot(ms, lambda: self._hide_bubble(token))

    def _hide_bubble(self, token):
        if token == self._bubble_token:
            self.bubble.hide()

    def _place_bubble(self):
        """Ставит облачко над головой питомца."""
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05 - self._mic_offset()
        bx = self._foot_x() - self.bubble.width() / 2.0
        by = head_y - self.bubble.height()
        bx = max(self.screen_left, min(self.screen_right - self.bubble.width(), bx))
        by = max(self.screen_top, by)
        self.bubble.move(int(round(bx)), int(round(by)))
