"""Монета отдельно от помощника. Щелчок — подбросить, зажать — перенести, ПКМ — закрыть."""
import sys

from PyQt6.QtCore import QObject
from PyQt6.QtWidgets import QApplication

from moneta import ActionSound, ParkourCoin


class Host(QObject):
    """Заменяет питомца: экран, настройки и звук."""
    _ActionSound = ActionSound
    _game_block = False

    def __init__(self):
        super().__init__()
        screen = QApplication.primaryScreen()
        area = screen.availableGeometry()
        self.screen_left = float(area.left())
        self.screen_right = float(area.left() + area.width())
        self.screen_top = float(area.top())
        self.screen_bottom = float(area.top() + area.height())
        self.dpr = screen.devicePixelRatio()
        self.cfg = {
            "body_height": 200,
            "coin_diameter": 0.7,     # размер монеты: доля от body_height
            "sound_enabled": True,
            "sound_volume": 0.35,     # громкость: от 0 до 1
        }


class StandaloneCoin(ParkourCoin):
    def remove(self):
        super().remove()
        QApplication.quit()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    coin = StandaloneCoin(Host())
    coin.spawn()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
