import os
import random
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QFileDialog
from .config import (
    BASE_DIR,
    DANCE_STATES,
    DEBUG_PATH,
    HAVE_AUDIO,
    LOOP_SOUND_STATES,
    MISLI_DIR,
    SOUND_EXTS,
    SOUND_STATE_LABELS,
    STATE_FOLDERS,
    STEP_SOUND_CFG,
    WALK_EXTRA_STATES,
    save_config,
)
from .i18n import T
from .menu_style import _ensure_footstep_file
from .sprites import _pose_log, find_all_sounds, find_sound


class PetSoundsMixin:
    # -------------------------------------------------------------------- звуки
    def _init_sounds(self, log):
        self.sounds = {}
        self.sound_state = None
        try:
            self._load_sounds(log)
        except Exception as exc:  # noqa: BLE001
            self.sounds = {}
            log(f"[звук] ошибка, звуки выключены: {exc!r}")

    def _sound_override_path(self, st):
        """Свой звук для действия (выбран в меню «Звуки») или None, если файла нет / не выбран."""
        p = (self.cfg.get("sound_overrides") or {}).get(st)
        if not isinstance(p, str) or not p.strip():
            return None
        if not os.path.isabs(p):
            p = os.path.join(BASE_DIR, p)
        return p if os.path.isfile(p) else None

    def _reload_all_sounds(self):
        """Перечитывает звуки действий (после выбора своего файла или Reset), без перезапуска питомца."""
        old = self.sounds
        self._stop_all_sounds()
        self.sounds = {}
        for snd in old.values():
            for obj in (getattr(snd, "effect", None), getattr(snd, "player", None), getattr(snd, "out", None)):
                if obj is not None:
                    try:
                        obj.deleteLater()
                    except Exception:  # noqa: BLE001
                        pass
        try:
            self._load_sounds(lambda s: None)
        except Exception as exc:  # noqa: BLE001
            _pose_log("перезагрузка звуков: " + repr(exc))

    def _pick_state_sound(self, st):
        """ПКМ -> ⚙ -> «Звуки» -> действие: выбрать любой звуковой файл с компьютера для этого действия."""
        name = T(SOUND_STATE_LABELS.get(st, st))
        cur = getattr(self.sounds.get(st), "path", "") or ""
        start = os.path.dirname(cur) if cur else BASE_DIR
        exts = " ".join("*" + e for e in SOUND_EXTS)
        path, _ = QFileDialog.getOpenFileName(None, T("Выбери звук: {}", name), start,
                                              T("Звуки") + " (" + exts + ");;" + T("Все файлы") + " (*.*)")
        if not path:
            return
        if not path.lower().endswith(SOUND_EXTS):
            self._show_song_bubble(T("Этот формат не подходит: нужен {}", ", ".join(SOUND_EXTS)),
                                   QColor(120, 60, 60, 240), 4.0)
            return
        try:
            rel = os.path.relpath(path, BASE_DIR)
            store = path if rel.startswith("..") else rel
        except ValueError:
            store = path          # другой диск
        ov = dict(self.cfg.get("sound_overrides") or {})
        ov[st] = store
        self.cfg["sound_overrides"] = ov
        save_config(self.cfg)
        self._reload_all_sounds()
        self._show_song_bubble(T("Звук «{}»: {}", name, os.path.basename(path)), QColor(90, 90, 110, 240), 3.5)

    def _reset_sounds(self):
        """Reset: все звуки снова такие, как по умолчанию (из папок кадров)."""
        self.cfg["sound_overrides"] = {}
        save_config(self.cfg)
        self._reload_all_sounds()
        self._show_song_bubble(T("Звуки сброшены: всё как по умолчанию"), QColor(90, 90, 110, 240), 3.5)

    def _walk_step_volume(self, slider_vol):
        """Громкость шага: стандартный уровень задан положением ползунка walk_step_ref.
        Ползунок выше этого положения шаг не делает громче, ниже — делает тише (пропорционально)."""
        ratio = max(0.0, min(1.0, float(self.cfg.get("walk_step_volume", 0.10))))
        ref = float(self.cfg.get("walk_step_ref", 0.0) or 0.0)
        if ref <= 0.0:
            ref = slider_vol
        return max(0.0, min(1.0, ratio * min(slider_vol, ref)))

    def _load_sounds(self, log):
        if not self.cfg.get("sound_enabled", True):
            log("[звук] выключен в pet_config.json (sound_enabled)")
            return
        if not HAVE_AUDIO:
            log("[звук] QtMultimedia не найден, звуков не будет")
            return
        try:
            _ensure_footstep_file(log)
        except Exception as exc:  # noqa: BLE001 - сбой генерации не должен ломать остальные звуки
            log(f"[звук walk] ошибка генерации: {exc!r}")
        volume = max(0.0, min(1.0, float(self.cfg.get("sound_volume", 0.8))))
        if float(self.cfg.get("walk_step_ref", 0.0) or 0.0) <= 0.0 and volume > 0.0:
            self.cfg["walk_step_ref"] = volume      # нынешний уровень становится стандартным для шагов
            save_config(self.cfg)
        for st, folder in STATE_FOLDERS.items():
            if st in DANCE_STATES or st in WALK_EXTRA_STATES:
                continue   # под танец играет сама музыка, своего звука у него нет
            path = self._sound_override_path(st) or find_sound(os.path.join(BASE_DIR, folder))
            if not path and st == "walk":
                path = find_sound(os.path.join(BASE_DIR, "frames"))   # звук шага лежит в корне frames
            if not path:
                continue
            st_volume = volume
            if st == "walk":
                st_volume = self._walk_step_volume(volume)
            try:
                snd = self._ActionSound(self, path, st in LOOP_SOUND_STATES, st_volume)
                snd.path = path
                self.sounds[st] = snd
                mode = "по кругу" if st in LOOP_SOUND_STATES else "один раз"
                log(f"[звук {st}] {os.path.basename(path)} ({mode}, {snd.kind})")
            except Exception as exc:  # noqa: BLE001
                log(f"[звук {st}] не удалось загрузить {path}: {exc}")
        if not self.sounds:
            log("[звук] аудиофайлов в папках кадров не найдено")

    def _sync_sound(self, state: str):
        """При смене действия глушит вообще любой звук питомца и запускает новый —
        чтобы никогда не играли два звука одновременно."""
        if state == self.sound_state or self._game_block:
            return
        self._stop_all_sounds()
        self.sound_state = state
        if state in ("look", "udivlenie") and self._play_random_misli():
            return  # на осмотр играет случайный звук из misli вместо звука из frames_look
        new = self.sounds.get(state)
        if state == "hook" and self._bag_on:
            return  # с грушей звук играет не при входе в анимацию, а на каждый удар (_punch_sound)
        if new and state not in STEP_SOUND_CFG:   # звуки лазания и ходьбы играют по хватам/шагам, а не при входе в анимацию
            new.play()

    def _step_sound_check(self, state, n):
        """Короткий звук из папки кадров играет один раз на каждый хват рукой (лазание) или шаг (ходьба):
        в кадрах цикла, равномерно разнесённых (count за цикл, со сдвигом shift в долях цикла)."""
        snd = self.sounds.get(state)
        if snd is None or n <= 0 or self._game_block or self.sound_state != state:
            return
        key_count, key_shift = STEP_SOUND_CFG[state]
        count = max(1, int(self.cfg.get(key_count, 2)))
        shift = float(self.cfg.get(key_shift, 0.0))
        hits = {int(round((shift + k / float(count)) * n)) % n for k in range(count)}
        if self.frame_idx[state] % n in hits:
            snd.play()

    def _stop_all_sounds(self):
        """Глушит вообще любой звук питомца: обычные (walk/trip/...), случайные
        misli, таймер, «докачало» и предпрослушку в рамке обрезки. Вызывается
        перед запуском любого нового звука, чтобы два звука никогда не играли разом."""
        for snd in self.sounds.values():
            if snd.effect is not None:
                snd.effect.stop()
            elif snd.player is not None:
                snd.player.pause()
                snd.player.setPosition(0)
        for key, entry in self.__dict__.get("_file_players", {}).items():
            try:
                entry["player"].stop()
            except Exception:  # noqa: BLE001
                pass
        if self._trim_preview_player is not None:
            try:
                self._trim_preview_player.stop()
            except Exception:  # noqa: BLE001
                pass

    def _play_random_misli(self) -> bool:
        """Берёт один случайный звук из папки misli и играет его один раз.
        False — если звуков нет (тогда играет обычный звук из frames_look, если он есть)."""
        if not self.cfg.get("sound_enabled", True):
            return False
        files = find_all_sounds(os.path.join(BASE_DIR, MISLI_DIR))
        if not files:
            return False
        self._play_file("misli", random.choice(files))
        return True

    def _write_debug(self):
        try:
            with open(DEBUG_PATH, "w", encoding="utf-8") as f:
                f.write("\n".join(self._log_lines) + "\n")
        except OSError:
            pass
