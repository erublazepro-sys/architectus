"""Запуск куба отдельно, без помощника. ЛКМ — взять и бросить, ПКМ — закрыть."""
import ctypes
import sys
import time

from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QMenu

from kubik import ActionSound, ParkourCube


class Host(QObject):
    """Заменяет питомца: даёт кубу экран, пол, настройки и звук."""
    _ActionSound = ActionSound
    _game_block = False
    direction = 1

    def __init__(self):
        super().__init__()
        screen = QApplication.primaryScreen()
        full, avail = screen.geometry(), screen.availableGeometry()
        self.screen_left = float(full.left())
        self.screen_right = float(full.left() + full.width())
        self.screen_top = float(full.top())
        self.screen_bottom = float(full.top() + full.height())
        self.ground_y = float(avail.top() + avail.height())   # пол — верх панели задач
        self.dpr = screen.devicePixelRatio()
        self.cfg = {"body_height": 200, "parkour_cube_size": 0.4,
                    "sound_enabled": True, "sound_volume": 0.8}

    def _foot_x(self):
        return (self.screen_left + self.screen_right) / 2.0

    def raise_(self):
        pass

    def _get_surfaces(self, max_age):
        return [(self.screen_left, self.ground_y, self.screen_right, "ground")]

    @staticmethod
    def _left_button_down():
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            key = 0x02 if user32.GetSystemMetrics(23) else 0x01
            return bool(user32.GetAsyncKeyState(key) & 0x8000)
        return bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton)


class StandaloneCube(ParkourCube):
    def contextMenuEvent(self, event):
        menu = QMenu(self)
        close = menu.addAction("Закрыть")
        if menu.exec(event.globalPos()) == close:
            self.remove()
            QApplication.quit()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    cube = StandaloneCube(Host())
    cube.spawn()
    last = [time.perf_counter()]

    def tick():
        now = time.perf_counter()
        cube.step(now - last[0])
        last[0] = now

    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(tick)
    timer.start(15)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()