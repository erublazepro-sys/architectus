from . import i18n
import os
import time
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QSlider, QWidget, QWidgetAction
from PyQt6.QtGui import QColor, QCursor, QImage
from PyQt6.QtCore import QRect, QTimer, Qt
from .weather import (
    ALARM_DEFAULT_CITY,
    ALARM_REGIONS,
    WEATHER_SOURCE,
    _ALARM_LANG_IDX,
    alarm_city_name,
)
from .info_windows import AboutLicenseWindow, TermsWindow
from .config import BASE_DIR, MISLI_DIR, SOUND_STATE_LABELS, STATE_FOLDERS, save_config
from .i18n import T, UI_LANGS, UI_LANG_SPEECH, set_menu_theme, set_ui_lang
from .sensors import read_app_load
from .library import library_info
from .winhooks import PREDICTION_GAMES
from .image_buffer import PetMenu
from .menu_style import _style_blueprint_menu, set_menu_sound_cfg
from .sprites import alpha_bbox, find_all_sounds


class PetMenuMixin:
    def _build_games_menu(self, menu):
        """ПКМ -> «🔮 Предсказания». Галочка — игра открыта; выбрать ещё раз — закрыть."""
        self._game_prepare()          # пока выбирают игру, Python уже загружается
        games_menu = menu.addMenu(T("🔮 Предсказания"))
        _style_blueprint_menu(games_menu)
        actions = {}
        for key, title, _folder, _script in PREDICTION_GAMES:
            a = games_menu.addAction(T(title))
            a.setCheckable(True)
            a.setChecked(self._game_running(key))
            actions[a] = key
        return actions

    # ------------------------------------------------------------------ меню
    def _show_menu(self, pos):
        menu = PetMenu(self)
        set_menu_sound_cfg(self.cfg)
        _style_blueprint_menu(menu)
        self._menu_choice = None

        def fx_button(text, kind, phase=0.0):
            """Пункт меню. Без мигания, дрожи и переливов (kind и phase оставлены для совместимости)."""
            return menu.addAction(text)

        a_weather = fx_button(T("🌤 Погода"), "blink")     # самая первая кнопка — проверить погоду ещё раз
        a_buffer = a_buffer_clear = None
        if self.buffer_win.count():                         # «Буфер» — только если в него что-то перетащили
            label = T("📋 Буфер") + " (%d)" % self.buffer_win.count()
            bsub = menu.addMenu(label)
            _style_blueprint_menu(bsub)
            a_buffer = bsub.addAction(T("Открыть буфер"))
            a_buffer_clear = bsub.addAction(T("Очистить буфер"))
        menu.addSeparator()

        timer_actions = {}
        for minutes, title in self._TIMER_CHOICES:        # три кнопки таймера мигают, как тикающий таймер
            timer_actions[fx_button(T(title), "blink")] = minutes
        a_cancel = None
        if self._timer_end is not None:
            left = max(0.0, self._timer_end - time.monotonic())
            a_cancel = menu.addAction(T("Отменить таймер (осталось {})", self._fmt_time(left)))
        menu.addSeparator()
        a_cpu = fx_button(T("Температура процессора"), "shake")           # красные, подрагивают
        a_gpu = fx_button(T("Температура видеокарты"), "shake", 0.7)
        menu.addSeparator()
        vol_label = menu.addAction(self._vol_label_text())
        vol_label.setEnabled(False)
        vol_slider = QSlider(Qt.Orientation.Horizontal)             # обычный ползунок, без подсветки
        vol_slider.setStyleSheet(
            "QSlider { background: transparent; padding: 4px 8px; }"
            "QSlider::groove:horizontal { height: 4px; background: #5a5a5a; border-radius: 2px; }"
            "QSlider::sub-page:horizontal { background: #4aa3ff; border-radius: 2px; }"
            "QSlider::handle:horizontal { background: #e6e6e6; width: 12px; margin: -5px 0; border-radius: 6px; }")
        vol_slider.setRange(0, 100)
        vol_slider.setValue(int(round(max(0.0, min(1.0, float(self.cfg.get("sound_volume", 0.8)))) * 100)))
        vol_slider.setFixedWidth(150)
        vol_slider.valueChanged.connect(lambda v: self._on_volume_slider(v, vol_label))
        vol_slider.sliderReleased.connect(lambda: save_config(self.cfg))
        # справа от ползунка — маленький цветной индикатор: сколько сам питомец грузит систему
        load_text, load_color, load_tip = self._load_indicator()
        load_label = QLabel(load_text)
        load_label.setStyleSheet(f"color:{load_color}; font: bold 9pt 'Segoe UI'; background: transparent;")
        load_label.setToolTip(load_tip)
        vol_row = QWidget()
        vol_row_l = QHBoxLayout(vol_row)
        vol_row_l.setContentsMargins(8, 2, 8, 2)
        vol_row_l.setSpacing(6)
        vol_row_l.addWidget(vol_slider, 1)
        vol_row_l.addWidget(load_label, 0)
        vol_action = QWidgetAction(menu)
        vol_action.setDefaultWidget(vol_row)
        menu.addAction(vol_action)
        menu.addSeparator()
        a_transp = fx_button(T("Выключить режим прозрачности") if self.transparency      # сиреневый -> фиолетовый
                             else T("Режим прозрачности"), "violet")
        a_translate = fx_button(T("Выключить режим переводчика") if self.translating
                                else T("Режим переводчик"), "violet", 1.3)
        menu.addSeparator()
        games_actions = self._build_games_menu(menu)
        menu.addSeparator()
        settings_actions = self._build_settings_menu(menu)
        a_exit = menu.addAction(T("Выход"))
        menu.addSeparator()
        a_about = menu.addAction(T("О программе / Лицензия"))
        a_terms = menu.addAction(T("Условия использования"))   # самый нижний пункт
        self._menu_opened(menu)
        # когда меню появится на экране, узнаём, где оно, и идём к нему
        QTimer.singleShot(40, lambda: self._menu_geometry_ready(menu))
        act = menu.exec(pos)
        if act is None:                      # клик по анимированной кнопке закрывает меню сам
            act = self._menu_choice
        self._menu_choice = None
        self._menu_closed()
        if act is None:
            return
        if act == a_weather:
            self._weather_start(True)
        elif a_buffer is not None and act == a_buffer:
            self._buffer_open()
        elif a_buffer_clear is not None and act == a_buffer_clear:
            self._buffer_clear()
        elif act in timer_actions:
            self._start_timer(timer_actions[act])
        elif act == a_cancel and a_cancel is not None:
            self._cancel_timer()
        elif act == a_cpu:
            self._ask_temp("cpu")
        elif act == a_gpu:
            self._ask_temp("gpu")
        elif act == a_transp:
            self._toggle_transparency()
        elif act == a_translate:
            self._toggle_translate()
        elif act in games_actions:
            self._game_toggle(games_actions[act])
        elif act in settings_actions:
            settings_actions[act]()
        elif act == a_exit:
            QApplication.quit()
        elif act == a_terms:
            self._show_terms()
        elif act == a_about:
            self._show_about()

    def _show_about(self):
        """Окно «О программе / Лицензия» (GPL v3, сторонние компоненты, ссылка на репозиторий)."""
        if getattr(self, "about_win", None) is None:
            self.about_win = AboutLicenseWindow()
            self.about_win.terms_cb = self._show_terms
        w = self.about_win
        scr = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        g = scr.availableGeometry()
        w.move(g.center().x() - w.width() // 2, g.center().y() - w.height() // 2)
        w.show()
        w.raise_()
        w.activateWindow()

    # ---- заглушка «В разработке»: красная надпись над питомцем на месте убранной функции
    def _stub(self, feature, seconds=4.5):
        try:
            self._show_song_bubble(T("В разработке: {}", T(feature)), QColor(200, 25, 25, 245), seconds)
        except Exception:  # noqa: BLE001
            pass

    def _show_terms(self):
        """Открывает окно с условиями использования (на языке интерфейса)."""
        if self.terms_win is None:
            self.terms_win = TermsWindow()
        w = self.terms_win
        w.fill(i18n.UI_LANG)
        scr = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        g = scr.availableGeometry()
        w.resize(min(600, g.width() - 40), min(640, g.height() - 60))
        w.move(g.center().x() - w.width() // 2, g.center().y() - w.height() // 2)
        w.show()
        w.raise_()
        w.activateWindow()

    def _build_settings_menu(self, menu):
        """Шестерёнка в меню ПКМ: по нажатию раскрывается маленькое подменю настроек.
        Чтобы добавить пункт:
            a = sub.addAction("Название"); actions[a] = self._какой_то_метод
        Возвращает {QAction: функция} — выбранный пункт вызывается из _show_menu."""
        actions = {}
        sub = menu.addMenu(T("⚙ Настройки"))
        _style_blueprint_menu(sub)
        # --- тема меню: «Обычная» (чёрное окошко) или «Архитектус» (чертёж)
        theme_menu = sub.addMenu(T("🎨 Тема"))
        _style_blueprint_menu(theme_menu)
        for code, label in (("classic", T("Обычная")), ("blueprint", T("Архитектус"))):
            a = theme_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(code == i18n.MENU_THEME)
            actions[a] = (lambda c=code: self._set_menu_theme(c))
        # --- язык интерфейса
        lang_menu = sub.addMenu(T("🌐 Язык"))
        _style_blueprint_menu(lang_menu)
        for code, name in UI_LANGS:
            a = lang_menu.addAction(name)
            a.setCheckable(True)
            a.setChecked(code == i18n.UI_LANG)
            actions[a] = (lambda c=code: self._set_ui_language(c))
        # --- мой город (для погоды)
        city_key = str(self.cfg.get("air_city", ALARM_DEFAULT_CITY))
        air_menu = sub.addMenu(T("📍 Мой город: {}", alarm_city_name(city_key)))
        _style_blueprint_menu(air_menu)
        pick_menu = air_menu
        li = _ALARM_LANG_IDX.get(i18n.UI_LANG, 0)
        for region, _stem, names, cities in ALARM_REGIONS:
            if region in ("kyiv_city", "sevastopol"):      # город-регион: сразу пункт
                key = cities[0][0]
                a = pick_menu.addAction(names[li])
                a.setCheckable(True)
                a.setChecked(key == city_key)
                actions[a] = (lambda k=key: self._set_air_city(k))
                continue
            here = (city_key == "obl:" + region) or any(c[0] == city_key for c in cities)
            reg_menu = pick_menu.addMenu(("● " if here else "") + names[li])
            _style_blueprint_menu(reg_menu)
            a = reg_menu.addAction(T("Вся область"))
            a.setCheckable(True)
            a.setChecked(city_key == "obl:" + region)
            actions[a] = (lambda k="obl:" + region: self._set_air_city(k))
            reg_menu.addSeparator()
            for c in cities:
                a = reg_menu.addAction(c[1:4][li])
                a.setCheckable(True)
                a.setChecked(c[0] == city_key)
                actions[a] = (lambda k=c[0]: self._set_air_city(k))
        air_menu.addSeparator()
        a = air_menu.addAction(WEATHER_SOURCE)
        a.setEnabled(False)
        a = air_menu.addAction(T("🌤 Погода при запуске"))
        a.setCheckable(True)
        a.setChecked(bool(self.cfg.get("weather_greet", True)))
        actions[a] = self._toggle_weather_greet
        a = air_menu.addAction(T("Показать погоду сейчас"))
        actions[a] = (lambda: self._weather_start(True))
        # --- «Библиотека знаний»: подсказки режима прозрачности из своей офлайн-базы (папка library)
        lib_menu = sub.addMenu(T("📚 Библиотека знаний"))
        _style_blueprint_menu(lib_menu)
        info = library_info(BASE_DIR, str(self.cfg.get("transparency_wiki", "ru")),
                            str(self.cfg.get("library_dir", "")))
        a = lib_menu.addAction(T("Статей: {}, дамп {}", *info) if info
                               else T("Библиотеки нет: запусти build_library.py"))
        a.setEnabled(False)
        a = lib_menu.addAction(T("Искать в библиотеке"))
        a.setCheckable(True)
        a.setChecked(bool(self.cfg.get("library_enabled", True)))
        actions[a] = (lambda: self._toggle_library_option("library_enabled", True))
        a = lib_menu.addAction(T("Википедия, если в библиотеке нет"))
        a.setCheckable(True)
        a.setChecked(bool(self.cfg.get("library_wiki_fallback", False)))
        actions[a] = (lambda: self._toggle_library_option("library_wiki_fallback", False))
        # --- «Звуки»: для каждого действия со звуком можно выбрать свой файл; Reset — вернуть стандартные
        snd_menu = sub.addMenu(T("🔊 Звуки"))
        _style_blueprint_menu(snd_menu)
        misli_on = bool(find_all_sounds(os.path.join(BASE_DIR, MISLI_DIR)))
        listed = 0
        for st in STATE_FOLDERS:
            if st not in self.sounds:
                continue
            if st in ("look", "udivlenie") and misli_on:
                continue            # на осмотр играют случайные звуки из папки misli — свой звук тут не слышен
            own = self._sound_override_path(st)
            cur = os.path.basename(getattr(self.sounds[st], "path", "") or "")
            a = snd_menu.addAction(("● " if own else "") + T(SOUND_STATE_LABELS.get(st, st)) + ": " + cur)
            actions[a] = (lambda s=st: self._pick_state_sound(s))
            listed += 1
        if not listed:
            a = snd_menu.addAction(T("Звуков нет"))
            a.setEnabled(False)
        snd_menu.addSeparator()
        a = snd_menu.addAction("↺ Reset")
        actions[a] = self._reset_sounds
        return actions

    def _toggle_library_option(self, key, default):
        """Галочки в ⚙ -> «Библиотека знаний»: сохраняются сразу, перезапуск не нужен."""
        self.cfg[key] = not bool(self.cfg.get(key, default))
        save_config(self.cfg)

    def _set_menu_theme(self, theme):
        """Тема меню по ПКМ: «Обычная» (чёрное окошко) или «Архитектус» (чертёж). Меню собирается
        заново при каждом нажатии ПКМ, так что новая тема видна сразу со следующего раза."""
        set_menu_theme(theme)
        self.cfg["menu_theme"] = i18n.MENU_THEME
        save_config(self.cfg)
        name = T("Обычная") if i18n.MENU_THEME == "classic" else T("Архитектус")
        self._show_song_bubble(T("Тема: {}", name), QColor(90, 90, 110, 240), 3.0)

    def _set_ui_language(self, lang):
        """Меняет язык всего помощника: надписи, меню, окошки, а заодно язык распознавания
        речи и Википедию для подсказок."""
        set_ui_lang(lang)
        cfg = self.cfg
        cfg["ui_lang"] = i18n.UI_LANG
        cfg["transparency_lang"] = UI_LANG_SPEECH[i18n.UI_LANG]
        cfg["transparency_wiki"] = i18n.UI_LANG
        save_config(cfg)
        # окошки, которые уже на экране, перерисовываем
        if getattr(self, "translate_win", None) is not None and self.translate_win.isVisible():
            self.translate_win.set_text(T("Слушаю…"), listening=True)
        name = dict(UI_LANGS).get(i18n.UI_LANG, i18n.UI_LANG)
        self._show_song_bubble(T("Язык: {}", name), QColor(90, 90, 110, 240), 3.0)

    # ------------------------------------------------- индикатор нагрузки (ПКМ, у громкости)
    def _load_indicator(self):
        """(текст, цвет, подсказка) — сколько сам питомец грузит систему: ЦП + ОЗУ + видеокарта."""
        data, note = read_app_load()
        overall = data.get("overall")
        if overall is None:
            return "⚡—", "#9a9aa8", note or T("{}: нет данных", T("Процессор"))
        pct = int(round(min(100.0, overall)))
        if pct < 15:
            color = "#58d68d"      # зелёный — почти не грузит
        elif pct < 40:
            color = "#f4c430"      # жёлтый — заметно
        else:
            color = "#e74c3c"      # красный — сильно грузит
        parts = []
        for key, label in (("cpu", T("Процессор")), ("ram", T("Память")), ("gpu", T("Видеокарта"))):
            v = data.get(key)
            parts.append(f"{label}: {int(round(v))}%" if v is not None else T("{}: нет данных", label))
        return f"⚡{pct}%", color, " · ".join(parts)

    # --------------------------------------------------------- громкость звуков
    def _vol_label_text(self):
        pct = int(round(max(0.0, min(1.0, float(self.cfg.get("sound_volume", 0.8)))) * 100))
        return T("Громкость: {}%", pct)

    def _on_volume_slider(self, value, label_action):
        """Тянем полоску в меню — громкость меняется сразу же, у всех звуков."""
        vol = max(0.0, min(1.0, value / 100.0))
        self.cfg["sound_volume"] = vol
        label_action.setText(T("Громкость: {}%", value))
        self._apply_volume(vol)
        self._games_write_volume()

    def _apply_volume(self, vol):
        """Меняет громкость уже загруженных звуков на лету, без перезапуска питомца."""
        vol = max(0.0, min(1.0, vol))
        for st, snd in self.sounds.items():
            v = self._walk_step_volume(vol) if st == "walk" else vol     # шаг: выше стандарта не растёт
            if snd.effect is not None:
                snd.effect.setVolume(v)
            else:
                snd.out.setVolume(v)
        for entry in self.__dict__.get("_file_players", {}).values():
            try:
                entry["out"].setVolume(vol)
            except Exception:  # noqa: BLE001
                pass
        if self._trim_preview_out is not None:
            try:
                self._trim_preview_out.setVolume(vol)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------ питомец возле меню (hook)
    def _menu_can_hook(self):
        return (self.has_frames and self._has_pool("hook") and not self.dragging
                and not self.falling and not self.jumping and not self.climbing
                and self.current_surface is not None)

    def _menu_opened(self, menu=None):
        self.hook_target_x = None
        self.hook_arrived = False
        self._bag_on = False
        self._bag_abs_y = None
        self._bag_prev_ext = False
        self._hook_pending = False
        self._hook_menu = None
        self.punch_bag.reset()
        # ПКМ в тот момент, когда сбрасывают верёвку или он уже лезет по ней:
        # верёвку затягивают наверх, а питомец бросает лазание и идёт бить грушу
        # (во время самого лазания — сначала падает вниз).
        if (self.has_frames and self._has_pool("hook") and not self.dragging
                and not self.falling and not self.jumping
                and (self.climbing or (self.looking and self.look_reason == "wall"))):
            was_climbing = self.climbing
            if self.rope is not None and self.rope.active:
                self.rope.pull_up()
            if was_climbing:
                self._start_fall(0.0)
                self._hook_pending = True      # дальше — в _tick_ground, когда приземлится
                self._hook_menu = menu
            else:
                self._stop_look()              # стоит у стенки: просто перестаёт оглядываться
                self.frame_idx["walk"] = 0
                self.anim_accum = 0.0
        self.menu_open = self._menu_can_hook()

    def _menu_geometry_ready(self, menu):
        """Меню уже на экране: встаём слева от него (если места нет — справа),
        лицом к меню. Место считаем по тому, как далеко анимация достаёт вперёд
        (руки при ударах), чтобы фигура не заходила за меню."""
        if not self.menu_open or not menu.isVisible() or self.current_surface is None:
            return
        g = menu.geometry()
        s_left, _, s_right, _ = self.current_surface
        margin = self.body_half_w + 2.0
        lo = max(self.screen_left, s_left) + margin
        hi = min(self.screen_right, s_right) - margin
        gap = 12.0
        pool = self.pools.get("hook")
        # груша висит между питомцем и меню: оставляем под неё место
        bag = self.punch_bag
        bag_on = bool(self.cfg.get("punching_bag", True)) and bool(pool) and bool(pool.get("fwd"))
        if bag_on:
            bag.set_size(float(self.cfg["body_height"]), float(self.cfg.get("bag_size", 1.0)))
            gap += bag.bw + 4.0
        reach = float(pool.get("reach", 0.0)) if pool else 0.0
        reach = max(reach, self.body_half_w)
        self.hook_reach = reach
        limit_left = g.left() - gap     # смотрит вправо: руки левее этой линии
        limit_right = g.right() + gap   # смотрит влево: руки правее этой линии
        left_x = limit_left - reach
        right_x = limit_right + reach
        if left_x >= lo:
            target, face, limit = min(left_x, hi), 1, limit_left
        elif right_x <= hi:
            target, face, limit = max(right_x, lo), -1, limit_right
        else:
            # места нет ни там, ни там: стоит где стоит, лицом к меню
            target = max(lo, min(hi, self._foot_x()))
            face = 1 if g.center().x() >= self._foot_x() else -1
            limit = limit_left if face == 1 else limit_right
            bag_on = False                 # места нет — без груши
        self._bag_on = bag_on
        self.hook_face = face
        self.hook_limit_x = limit
        self.hook_target_x = target

    def _bag_calc_fist(self):
        """Замеряет, на какой высоте кулак в самом вытянутом кадре удара, — на этой высоте
        вешаем грушу. Не получилось замерить — берём высоту груди."""
        bh = float(self.cfg["body_height"])
        self._bag_abs_y = self._feet_y() - bh * 0.55
        try:
            pool = self.pools.get("hook")
            fwd = (pool or {}).get("fwd") or []
            if not fwd:
                return
            idx = max(range(len(fwd)), key=lambda i: fwd[i])
            frames, mirrored = self.sprites.get("hook", ([], []))
            lst = mirrored if self.hook_face == 1 else frames
            if not len(lst):
                return
            pm = lst[idx % len(lst)]
            img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
            dpr = max(1.0, float(pm.devicePixelRatio()))
            bb = alpha_bbox(img)
            if bb is None:
                return
            band = 10                                  # самые крайние пиксели вперёд — это кулак
            if self.hook_face == 1:
                x0 = max(0, bb.right() - band + 1)
            else:
                x0 = bb.left()
            crop = img.copy(QRect(x0, 0, min(band, img.width() - x0), img.height()))
            fb = alpha_bbox(crop)
            if fb is None:
                return
            fist_y = self.y + (fb.top() + fb.bottom()) / 2.0 / dpr
            dy = self._feet_y() - fist_y
            if 0.15 * bh <= dy <= 1.2 * bh:
                self._bag_abs_y = fist_y
        except Exception:  # noqa: BLE001
            pass

    def _punch_sound(self):
        """Звук из frames_hook: по разу на каждый удар кулаком по груше."""
        if self._game_block:
            return
        self._sync_sound("hook")
        snd = self.sounds.get("hook")
        if snd is not None:
            snd.play()

    def _update_bag(self, dt):
        """Боксёрская груша у меню: висит там, куда бьёт кулак, и качается от каждого удара."""
        bag = self.punch_bag
        if not (self._bag_on and self.menu_open and self.hook_limit_x is not None and self.has_frames):
            if bag.isVisible():
                bag.hide()
                bag.reset()
            return
        face = self.hook_face
        bag.face = face
        if self.hook_arrived and self.current_state == "hook" and self._bag_abs_y is None:
            self._bag_calc_fist()
        center_y = self._bag_abs_y if self._bag_abs_y is not None \
            else self._feet_y() - float(self.cfg["body_height"]) * 0.55
        # передняя поверхность груши — на линии, до которой достаёт кулак
        px = self.hook_limit_x + face * (bag.bw / 2.0 - 2.0)
        pivot_y = center_y - bag.L
        bag.move(int(round(px - bag.width() / 2.0)), int(round(pivot_y - bag.PIVOT_Y)))
        if not bag.isVisible():
            bag.show()
            self.raise_()                       # питомец поверх груши: кулак виден «в» неё
        if self.hook_arrived and self.current_state == "hook":
            fwd = (self.pools.get("hook") or {}).get("fwd") or []
            if fwd:
                lo, hi = min(fwd), max(fwd)
                if hi - lo > 4.0:
                    v = (self._frame_metric("hook", "fwd", self.frame_idx.get("hook", 0)) - lo) / (hi - lo)
                    ext = v >= 0.85
                    if ext and not self._bag_prev_ext:
                        bag.hit(0.7 + 0.3 * v)
                        self._punch_sound()          # звук на каждый удар по груше
                    self._bag_prev_ext = ext
        else:
            self._bag_prev_ext = False
        bag.step(dt)

    def _tick_menu_walk(self, dt):
        """Пока меню открыто: идёт к месту возле меню, потом стоит (hook)."""
        if self.hook_arrived or self.hook_target_x is None:
            return
        fx = self._foot_x()
        diff = self.hook_target_x - fx
        step = self._walk_speed() * dt
        if abs(diff) <= max(step, 1.0):
            self._set_foot_x(self.hook_target_x)
            self.direction = self.hook_face
            self._align_switch("walk", self.frame_idx["walk"], "hook", 0)
            if self.hook_limit_x is not None:
                # после выравнивания фигура могла чуть сместиться — не даём рукам
                # зайти за кромку меню
                fx_now = self._foot_x()
                if self.hook_face == 1:
                    fx_now = min(fx_now, self.hook_limit_x - self.hook_reach)
                else:
                    fx_now = max(fx_now, self.hook_limit_x + self.hook_reach)
                self._set_foot_x(fx_now)
                self._apply_position()
            self.frame_idx["hook"] = 0
            self.anim_accum = 0.0
            self.hook_arrived = True
        else:
            self.direction = 1 if diff > 0 else -1
            self._set_foot_x(fx + step * self.direction)

    def _menu_closed(self):
        """Меню закрыли (выбрали пункт или нажали мимо) — идёт дальше."""
        was_hook = self.menu_open and self.hook_arrived and self.current_state == "hook"
        if was_hook:
            self._align_switch("hook", self.frame_idx["hook"], "walk", 0)
            self.frame_idx["walk"] = 0
            self.anim_accum = 0.0
        self.menu_open = False
        self._hook_pending = False
        self._hook_menu = None
        self.hook_arrived = False
        self._bag_on = False
        self.punch_bag.hide()
        self.punch_bag.reset()
        # меню закрыли — звук боксирования (frames_hook) сразу замолкает
        hook_snd = self.sounds.get("hook")
        if hook_snd:
            hook_snd.stop()
        self.hook_target_x = None
        self.hook_limit_x = None
