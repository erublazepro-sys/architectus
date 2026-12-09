"""Запуск монеты без чёрного окна. Если что-то пошло не так — покажет ошибку."""
import ctypes
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "coin_error.txt")


def report(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write(f"Python: {sys.executable}\n{sys.version}\n\n{text}")
    except OSError:
        pass
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(
            None, f"{text[-1200:]}\nПолный текст: {LOG}", "Монета не запустилась", 0x10)
    else:
        print(text, file=sys.stderr)
    os._exit(1)


sys.excepthook = report
sys.path.insert(0, HERE)
os.chdir(HERE)

try:
    import run_coin
    run_coin.main()
except Exception:
    report(*sys.exc_info())
