# Architectus — запускалка мини-игр
# Copyright (C) 2026 erublazepro
# SPDX-License-Identifier: GPL-3.0-or-later
"""Запускалка мини-игр помощника. Лежит рядом с main.py, сама по себе не запускается.

1. Заранее загружает PyQt6 и ждёт команду от main.py — игра открывается быстрее.
2. Подчиняет звуки игры ползунку громкости помощника (файл game_volume.txt),
   не меняя код самих игр.
"""
import json
import os
import runpy
import sys
import weakref

_volume_file = ""
_volume = 1.0
_outputs = weakref.WeakSet()
_timer = None


def _read_volume():
    global _volume
    try:
        with open(_volume_file, encoding="utf-8") as f:
            _volume = max(0.0, min(1.0, float(f.read().strip())))
    except (OSError, ValueError):
        pass                      # файл как раз переписывается — оставляем прежнюю громкость


def _refresh():
    old = _volume
    _read_volume()
    if _volume != old:
        for obj in list(_outputs):
            try:
                obj._apply()
            except RuntimeError:  # Qt-объект уже удалён
                pass


def _start_timer():
    """Следит за ползунком, пока игра открыта."""
    global _timer
    from PyQt6.QtCore import QCoreApplication, QTimer
    if _timer is None and QCoreApplication.instance() is not None:
        _timer = QTimer()
        _timer.timeout.connect(_refresh)
        _timer.start(250)


def _scaled(base_class):
    """Тот же звуковой класс Qt, но его громкость умножается на громкость помощника."""
    class Scaled(base_class):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._base = 1.0
            _outputs.add(self)
            self._apply()
            _start_timer()

        def setVolume(self, value):
            self._base = float(value)
            self._apply()

        def _apply(self):
            base_class.setVolume(self, self._base * _volume)

    return Scaled


def _patch_sounds():
    try:
        from PyQt6 import QtMultimedia
    except ImportError:
        return
    for name in ("QSoundEffect", "QAudioOutput"):
        setattr(QtMultimedia, name, _scaled(getattr(QtMultimedia, name)))
    try:                          # winsound громкость не умеет: на нуле просто молчим
        import winsound
    except ImportError:
        return
    play = winsound.PlaySound
    winsound.PlaySound = lambda sound, flags: play(sound, flags) if _volume > 0 else None


def main():
    global _volume_file
    try:
        import PyQt6.QtCore, PyQt6.QtGui, PyQt6.QtWidgets  # noqa: E401,F401  (прогрев)
    except ImportError:
        pass
    _patch_sounds()

    line = sys.stdin.buffer.readline()
    if not line.strip():
        return                    # помощник закрылся, игра так и не понадобилась
    task = json.loads(line.decode("utf-8"))
    log = open(task["log"], "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log
    _volume_file = task["volume"]
    _read_volume()

    script = task["script"]
    folder = os.path.dirname(script)
    os.chdir(folder)
    sys.path.insert(0, folder)
    sys.argv = [script]
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main()
