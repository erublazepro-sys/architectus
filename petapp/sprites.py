import collections
import hashlib
import json
import math
import os
import pickle
import re
import statistics
import time
import zlib
from PyQt6.QtGui import QImage, QPainter, QPixmap
from PyQt6.QtCore import QRect, QSize, Qt
from concurrent.futures import ThreadPoolExecutor
from .config import (
    ALPHA_THRESHOLD,
    BASE_DIR,
    CANVAS_PAD,
    CLIMB_FLATTEN,
    CLIMB_GRIP_PART,
    CLIMB_SMOOTH,
    DANCE_STATES,
    FLATTEN_VERTICAL_STATES,
    POSE_GH,
    POSE_GW,
    POSE_VEL_STEP,
    ROPE_HAND_PART,
    SOUND_EXTS,
    STATE_FOLDERS,
    WALK_EXTRA_STATES,
    _ALPHA_TABLE,
)


# ----------------------------------------------------------------------------
# Загрузка и анализ кадров
# ----------------------------------------------------------------------------
def find_sound(folder: str):
    """Первый аудиофайл в папке кадров (или None)."""
    try:
        for name in sorted(os.listdir(folder)):
            if name.lower().endswith(SOUND_EXTS):
                return os.path.join(folder, name)
    except OSError:
        pass
    return None


def find_all_sounds(folder: str):
    """Все аудиофайлы в папке (пустой список, если папки нет)."""
    try:
        return [os.path.join(folder, name) for name in sorted(os.listdir(folder))
                if name.lower().endswith(SOUND_EXTS)]
    except OSError:
        return []


def find_sound_named(folder: str, stem: str):
    """Аудиофайл, имя которого начинается с stem (без учёта регистра), или None."""
    try:
        for name in sorted(os.listdir(folder)):
            base, ext = os.path.splitext(name)
            if ext.lower() in SOUND_EXTS and base.lower().startswith(stem.lower()):
                return os.path.join(folder, name)
    except OSError:
        pass
    return None


def find_sound_except(folder: str, stems):
    """Первый аудиофайл в папке, кроме тех, что начинаются с одного из stems."""
    try:
        for name in sorted(os.listdir(folder)):
            base, ext = os.path.splitext(name)
            if ext.lower() not in SOUND_EXTS:
                continue
            if any(base.lower().startswith(st.lower()) for st in stems):
                continue
            return os.path.join(folder, name)
    except OSError:
        pass
    return None


def image_bytes(img: QImage) -> bytes:
    return img.constBits().asstring(img.sizeInBytes())


def alpha_bbox(img: QImage):
    """Прямоугольник непрозрачных пикселей (или None для пустого кадра)."""
    a = img.convertToFormat(QImage.Format.Format_Alpha8)
    w, h, bpl = a.width(), a.height(), a.bytesPerLine()
    data = image_bytes(a).translate(_ALPHA_TABLE)

    top = None
    bottom = -1
    left = w
    right = -1
    for y in range(h):
        row = data[y * bpl: y * bpl + w]
        stripped = row.lstrip(b"\x00")
        if not stripped:
            continue
        row_left = w - len(stripped)
        row_right = len(row.rstrip(b"\x00")) - 1
        if top is None:
            top = y
        bottom = y
        left = min(left, row_left)
        right = max(right, row_right)

    if top is None:
        return None
    return QRect(left, top, right - left + 1, bottom - top + 1)


def alpha_left_in_rows(img: QImage, y_from: int, y_to: int):
    """Самый левый непрозрачный пиксель в строках y_from..y_to (или None)."""
    a = img.convertToFormat(QImage.Format.Format_Alpha8)
    w, h, bpl = a.width(), a.height(), a.bytesPerLine()
    data = image_bytes(a).translate(_ALPHA_TABLE)
    left = None
    for y in range(max(0, y_from), min(h - 1, y_to) + 1):
        row = data[y * bpl: y * bpl + w]
        stripped = row.lstrip(b"\x00")
        if not stripped:
            continue
        row_left = w - len(stripped)
        left = row_left if left is None else min(left, row_left)
    return left


def alpha_centroid_in_rows(img: QImage, y_from: int, y_to: int):
    """Центр непрозрачных пикселей в строках y_from..y_to: (x, y) или None."""
    a = img.convertToFormat(QImage.Format.Format_Alpha8)
    w, h, bpl = a.width(), a.height(), a.bytesPerLine()
    data = image_bytes(a).translate(_ALPHA_TABLE)
    sx = sy = 0.0
    cnt = 0
    for y in range(max(0, y_from), min(h - 1, y_to) + 1):
        row = data[y * bpl: y * bpl + w]
        if not row.strip(b"\x00"):
            continue
        for x, v in enumerate(row):
            if v:
                sx += x
                sy += y
                cnt += 1
    if cnt == 0:
        return None
    return sx / cnt, sy / cnt


def linear_fit(values):
    """Линейный тренд значений по номеру кадра (для удаления сдвига root motion)."""
    n = len(values)
    if n < 3:
        m = sum(values) / max(1, n)
        return [m] * n
    xs = range(n)
    mx = (n - 1) / 2.0
    my = sum(values) / n
    den = sum((x - mx) ** 2 for x in xs)
    k = sum((x - mx) * (v - my) for x, v in zip(xs, values)) / den if den else 0.0
    return [my + k * (x - mx) for x in xs]


def percentile(values, q):
    s = sorted(values)
    if not s:
        return 0.0
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return float(s[i])


def _load_frame(path):
    """Читает один кадр: (картинка, её байты, прямоугольник фигуры). Вызывается из нескольких
    потоков сразу — QImage можно читать и обрабатывать в потоках, пока каждый кадр свой."""
    img = QImage(path)
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        return None, None, None
    img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    return img, image_bytes(img), alpha_bbox(img)


def _pose_descriptor(img, bb):
    """Силуэт фигуры в кадре: вырезаем фигуру по рамке и сжимаем до маленькой
    сетки POSE_GW x POSE_GH (число = насколько клетка закрыта фигурой, 0..1).
    Не зависит от того, где фигура стоит в кадре и какого размера кадр."""
    small = img.copy(bb).scaled(
        POSE_GW, POSE_GH,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    out = []
    for y in range(POSE_GH):
        for x in range(POSE_GW):
            out.append(((small.pixel(x, y) >> 24) & 0xFF) / 255.0)
    return out


def _pose_velocities(descs, wrap):
    """Куда движется поза в каждом кадре: разница силуэтов между кадром "чуть
    позже" и кадром "чуть раньше". wrap=True — анимация зациклена."""
    n = len(descs)
    k = max(1, POSE_VEL_STEP)
    out = []
    for i in range(n):
        if wrap:
            a, b = descs[(i + k) % n], descs[(i - k) % n]
        else:
            a, b = descs[min(n - 1, i + k)], descs[max(0, i - k)]
        out.append([x - y for x, y in zip(a, b)])
    return out


def _pose_log(msg):
    """Пишет в pose_log.txt (рядом с main.py), что решил питомец при смене анимации.
    Файл сам обрезается, если стал большим."""
    try:
        path = os.path.join(BASE_DIR, "pose_log.txt")
        if os.path.exists(path) and os.path.getsize(path) > 200_000:
            os.remove(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except Exception:  # noqa: BLE001
        pass


_LOAD_THREADS = max(2, min(8, os.cpu_count() or 4))


def _frames_nearly_same(img_a, img_b, tol=2.5):
    """Два кадра почти одинаковые? Сравниваем уменьшенные копии по прозрачности
    (средняя разница меньше tol из 255)."""
    if img_a.size() != img_b.size():
        return False
    a = img_a.scaled(32, 64, Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    b = img_b.scaled(32, 64, Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    diff = 0
    for y in range(64):
        for x in range(32):
            diff += abs(((a.pixel(x, y) >> 24) & 0xFF) - ((b.pixel(x, y) >> 24) & 0xFF))
    return diff / (32.0 * 64.0) < tol


def _loop_smooth(vals, w):
    """Скользящее среднее по циклу анимации. По кругу (последний кадр рядом с первым)
    сглаживаем ТОЛЬКО если на стыке нет скачка. Если в кадрах зашит подъём вверх
    (поза в конце цикла выше, чем в начале), сглаживание через стык смешивало
    «верх» с «низом» — и как раз на перезапуске цикла питомец дёргался."""
    m = len(vals)
    if w <= 1 or m < 3:
        return list(vals)
    steps = sorted(abs(vals[i + 1] - vals[i]) for i in range(m - 1))
    typical = steps[len(steps) // 2]
    seam = abs(vals[0] - vals[-1])
    circular = seam <= max(1.5, 3.0 * typical)
    lo = -(w // 2)
    out = []
    for i in range(m):
        acc = 0.0
        for k in range(lo, lo + w):
            j = i + k
            j = j % m if circular else min(m - 1, max(0, j))
            acc += vals[j]
        out.append(acc / w)
    return out


def _load_pool_full(state: str, folder: str, log):
    """Загружает кадры одной анимации (полностью, из PNG).

    Все кадры обрезаются одним общим прямоугольником, так что персонаж
    остаётся ровно там, где его поставил Blender. Убирается только большой
    сдвиг через всю анимацию (root motion), если он есть.
    """
    from .transparency import PEREVOD_STATE, TRANSP_STATE
    if state in WALK_EXTRA_STATES:
        state = "walk"
    if not os.path.isdir(folder):
        log(f"[{state}] папка не найдена: {folder}")
        return None

    raw = []
    skipped_dupes = 0
    prev_bytes = None
    names = [n for n in sorted(os.listdir(folder))
             if n.lower().endswith(".png") and not n.lower().startswith("test_")]
    # кадры читаются сразу в нескольких потоках (раньше — по одному), порядок сохраняется
    with ThreadPoolExecutor(max_workers=_LOAD_THREADS) as ex:
        loaded = list(ex.map(_load_frame, (os.path.join(folder, n) for n in names)))
    for name, (img, b, bb) in zip(names, loaded):
        if img is None:
            continue
        if b == prev_bytes:
            # Одинаковый кадр подряд -> визуальная "запинка"
            skipped_dupes += 1
            continue
        prev_bytes = b
        if bb is None:
            continue
        raw.append((name, img, bb, b))

    if not raw:
        log(f"[{state}] нет пригодных кадров")
        return None

    # Последний кадр зацикленной анимации часто совпадает с первым
    # (Blender/Mixamo) -> при повторе один кадр показывается дважды.
    if (state in ("walk", "hang", "fall", "climb", "hook", "miska_stop", "idle", "sidit") or state in DANCE_STATES) \
            and len(raw) > 2 and raw[-1][3] == raw[0][3]:
        raw.pop()
        skipped_dupes += 1
    # У лазания последний кадр бывает не байт-в-байт, а ПОЧТИ как первый (Blender
    # отрендерил с крошечной разницей). Тогда на стыке цикла одна и та же поза
    # показывается два кадра подряд — питомец едет вверх, а поза «залипает»,
    # и кажется, что анимация дёрнулась и началась заново.
    if state == "climb" and len(raw) > 3 and _frames_nearly_same(raw[-1][1], raw[0][1]):
        raw.pop()
        skipped_dupes += 1

    n = len(raw)
    heights = [bb.height() for _, _, bb, _ in raw]
    widths = [bb.width() for _, _, bb, _ in raw]
    big_side = [max(bb.width(), bb.height()) for _, _, bb, _ in raw]

    if state == "walk":
        ref = statistics.median(heights)
    elif state in ("standup", "trip", "down"):
        ref = percentile(heights, 0.9)
    elif state == "fall":
        ref = statistics.median(big_side)
    elif state == "climbing":
        # Залезание: меряем по самым высоким кадрам (как у вставания).
        # Раньше мерили по одному последнему кадру — если он маленький
        # (персонаж присел, вышел из кадра, обрезан), вся анимация
        # раздувалась в несколько раз.
        ref = percentile(heights, 0.9)
    else:
        ref = percentile(heights, 0.75)

    # Защита: эталон не может быть намного меньше обычной высоты фигуры,
    # иначе анимация получится огромной
    ref = max(float(ref), 0.7 * float(statistics.median(heights)))

    # Root motion: персонаж реально уезжает по кадру за время анимации.
    # Убираем его ТОЛЬКО если сдвиг большой. Маленький "тренд" — это просто
    # движение ног, и его вычитание как раз и давало шатание вперёд-назад.
    trend_x = linear_fit([bb.left() + bb.width() / 2.0 for _, _, bb, _ in raw])
    drift_x = trend_x[-1] - trend_x[0]
    root_motion = abs(drift_x) > 0.3 * ref
    if root_motion:
        shifts = [int(round(trend_x[0] - t)) for t in trend_x]
    else:
        shifts = [0] * n

    # ОДИН общий прямоугольник на всю анимацию: все кадры остаются ровно
    # на своих местах относительно друг друга (как их отрендерил Blender)
    union = None
    for (_, _, bb, _), sh in zip(raw, shifts):
        r = bb.translated(sh, 0)
        union = r if union is None else union.united(r)

    # Где фигура находится в каждом кадре (относительно общего прямоугольника):
    # левый, верхний, правый, нижний край. Нужно, чтобы переходы между
    # анимациями (лазание -> залезание -> ходьба) были без скачков.
    boxes = []
    for (_, _, bb, _), sh in zip(raw, shifts):
        boxes.append((
            float(bb.left() + sh - union.left()),
            float(bb.top() - union.top()),
            float(bb.left() + bb.width() + sh - union.left()),
            float(bb.top() + bb.height() - union.top()),
        ))

    # Для лазания: где у каждого кадра руки (самая левая точка верхней части
    # фигуры, левая = в сторону стенки) относительно общего прямоугольника.
    # Руки держатся за край окна, ноги в расчёт не берутся.
    edges = []
    if state == "climb":
        for (_, img, bb, _), sh in zip(raw, shifts):
            part_h = max(1, int(round(bb.height() * CLIMB_GRIP_PART)))
            left = alpha_left_in_rows(img, bb.top(), bb.top() + part_h - 1)
            if left is None:
                left = bb.left()
            edges.append(float(left + sh - union.left()))
        # Правая и левая рука сменяют друг друга, это может давать мелкие скачки.
        # Слегка усредняем по кругу (цикл зациклен), чтобы убрать дёрганье.
        w = int(round(len(edges) * max(0.0, min(1.0, CLIMB_SMOOTH))))
        edges = _loop_smooth(edges, w)

    # Для верёвки: где у каждого кадра лазания руки (центр самой верхней части фигуры)
    hand_x, hand_y = [], []
    if state == "climb":
        for (_, img, bb, _), sh in zip(raw, shifts):
            part_h = max(2, int(round(bb.height() * ROPE_HAND_PART)))
            c = alpha_centroid_in_rows(img, bb.top(), bb.top() + part_h - 1)
            if c is None:
                c = (bb.left() + bb.width() / 2.0, float(bb.top()))
            hand_x.append(float(c[0] + sh - union.left()))
            hand_y.append(float(c[1] - union.top()))
        hand_x = _loop_smooth(hand_x, 3)
        hand_y = _loop_smooth(hand_y, 3)

    frames = []
    for (name, img, _, _), sh in zip(raw, shifts):
        if sh == 0:
            frames.append(img.copy(union))
        else:
            out = QImage(union.size(), QImage.Format.Format_ARGB32_Premultiplied)
            out.fill(0)
            p = QPainter(out)
            p.drawImage(sh - union.left(), -union.top(), img)
            p.end()
            frames.append(out)

    # anim_info.json от скрипта Blender: сколько персонаж реально прошёл
    # вперёд в анимации (камера Blender этот путь убрала из кадров)
    info = {}
    try:
        with open(os.path.join(folder, "anim_info.json"), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            info = data
    except (OSError, ValueError):
        pass

    log(
        f"[{state}] кадров: {n} (выкинуто дублей: {skipped_dupes}), "
        f"исходник {raw[0][1].width()}x{raw[0][1].height()}, "
        f"персонаж: высота {min(heights)}..{max(heights)} px, "
        f"ширина {min(widths)}..{max(widths)} px, эталон {ref:.0f} px, "
        f"сдвиг по X за анимацию: {drift_x:+.0f} px"
        + (" (root motion убран)" if root_motion else "")
        + (f", anim_info: путь вперёд {info.get('travel_per_frame', 0):.4f} роста/кадр"
           if info.get("root_motion") else "")
    )
    # Сколько пикселей кадра = 1 метр в сцене Blender (пишут новые скрипты).
    # По этому числу все анимации приводятся к ОДНОМУ размеру, как бы
    # персонаж ни сгибался, ни раскидывал руки и ни ложился.
    px_per_m = None
    try:
        v = float(info.get("px_per_m", 0) or 0)
        if v > 0:
            px_per_m = v
    except (TypeError, ValueError):
        px_per_m = None
    log(f"[{state}] единый масштаб: "
        + (f"есть (px_per_m = {px_per_m:.1f})" if px_per_m
           else "НЕТ — перерендери эту папку новым скриптом Blender"))

    # Лазание: где по вертикали находится "центр тяжести" фигуры в каждом кадре.
    # Из-за того, что корпус в анимации то поднимается, то опускается, питомец
    # при ровном подъёме окна выглядел так, будто его подбрасывает и сбрасывает.
    cy = []
    if state == "climb" and CLIMB_FLATTEN:
        for _, img, bb, _ in raw:
            small = img.copy(bb).scaled(
                24, 48, Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            rows = []
            for y in range(48):
                row = 0.0
                for x in range(24):
                    row += (small.pixel(x, y) >> 24) & 0xFF
                rows.append(row)
            # Раньше брали СРЕДНЕЕ по всей фигуре: когда нога задиралась вверх или
            # рука вытягивалась, «центр» прыгал, и весь кадр сдвигался — корпус
            # дёргался вниз-вверх. Медиана массы (линия, выше и ниже которой поровну
            # «тела») почти не реагирует на руки и ноги и следит за корпусом.
            sa = sum(rows)
            rel = bb.height() / 2.0
            if sa > 0:
                acc = 0.0
                for y, row in enumerate(rows):
                    if acc + row >= sa / 2.0:
                        frac = (sa / 2.0 - acc) / row if row > 0 else 0.5
                        rel = (y + frac) / 48.0 * bb.height()
                        break
                    acc += row
            cy.append(float(bb.top() + rel - union.top()))
        cy = _loop_smooth(cy, min(5, len(cy)))
        if cy:
            log(f"[climb] качание корпуса по вертикали: {max(cy) - min(cy):.0f} px кадра (убирается)")

    # Паспорта поз для плавной смены анимаций (см. POSE_* вверху файла)
    desc = [_pose_descriptor(img, bb) for _, img, bb, _ in raw]
    vel = _pose_velocities(
        desc, state in ("walk", "hang", "fall", "climb", "hook", "miska_stop", "idle", "sidit", TRANSP_STATE, PEREVOD_STATE))
    asp = [bb.width() / max(1.0, float(bb.height())) for _, _, bb, _ in raw]

    return {
        "frames": frames,
        "size": union.size(),
        "ref": float(ref),
        "px_per_m": px_per_m,
        "median_w": statistics.median(widths),
        "drift_per_frame": drift_x / max(1, n - 1),
        "edges": edges,
        "boxes": boxes,
        "info": info,
        "median_h": float(statistics.median(heights)),
        "desc": desc,
        "vel": vel,
        "asp": asp,
        "cy": cy,
        "hand_x": hand_x,
        "hand_y": hand_y,
    }


# ----------------------------------------------------------------------------
# Кэш готовых спрайтов на диске (папка _sprite_cache рядом с main.py)
# ----------------------------------------------------------------------------
# Первый запуск: кадры читаются из PNG, считаются, уменьшаются до экранного
# размера и сохраняются в _sprite_cache. Следующие запуски берут всё готовое
# оттуда — PNG вообще не открываются.
# Кэш сам обновляется, если в папке кадров что-то поменялось (добавил/удалил/
# перерендерил кадры), поменялся рост питомца, масштаб анимации или масштаб
# Windows. Папку _sprite_cache можно спокойно удалить — она создастся заново.
SPRITE_CACHE_DIR = os.path.join(BASE_DIR, "_sprite_cache")
SPRITE_CACHE_VERSION = 2
# Поменял расчёт кадров (лазание, сглаживание, выравнивание) — увеличь CLIMB_ALGO_VERSION,
# иначе питомец возьмёт из _sprite_cache старые, посчитанные по-старому кадры.
CLIMB_ALGO_VERSION = 2
SPRITE_LRU_FRAMES = 40   # сколько готовых кадров одной анимации держать в памяти


def _cache_safe_name(state: str) -> str:
    return re.sub(r"[^0-9A-Za-z_\-]", "_", state)


def _folder_fingerprint(folder: str) -> str:
    """Отпечаток папки кадров: имена, размеры и даты изменения файлов.
    Поменялся хоть один кадр — отпечаток другой, кэш пересчитается."""
    items = []
    for n in sorted(os.listdir(folder)):
        ln = n.lower()
        if (ln.endswith(".png") and not ln.startswith("test_")) or ln == "anim_info.json":
            st = os.stat(os.path.join(folder, n))
            items.append(f"{n}|{st.st_size}|{st.st_mtime_ns}")
    items.append(f"v{SPRITE_CACHE_VERSION}|{CLIMB_GRIP_PART}|{CLIMB_SMOOTH}|{ALPHA_THRESHOLD}"
                 f"|{CLIMB_FLATTEN}|c{CLIMB_ALGO_VERSION}")
    return hashlib.sha1("\n".join(items).encode("utf-8")).hexdigest()[:16]


def _cache_read(path: str, key: str):
    try:
        with open(path, "rb") as f:
            data = pickle.load(f)
        if isinstance(data, dict) and data.get("key") == key:
            return data
    except Exception:  # noqa: BLE001  (нет файла, битый файл — просто пересчитаем)
        pass
    return None


def _cache_write(path: str, data: dict):
    try:
        os.makedirs(SPRITE_CACHE_DIR, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            pickle.dump(data, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
    except Exception:  # noqa: BLE001  (не удалось записать — работаем без кэша)
        pass


def load_pool(state: str, folder: str, log):
    """Загружает анимацию: из кэша (быстро) или из PNG (первый раз).

    Из кэша берутся только посчитанные данные (размеры, рамки, эталон...).
    Сами картинки здесь не грузятся — готовые экранные кадры потом берёт
    render_layouts из своего кэша."""
    if not os.path.isdir(folder):
        log(f"[{state}] папка не найдена: {folder}")
        return None
    try:
        fp = _folder_fingerprint(folder)
    except OSError:
        fp = None
    path = os.path.join(SPRITE_CACHE_DIR, _cache_safe_name(state) + ".pool")

    if fp:
        data = _cache_read(path, fp)
        if (data is not None and "desc" in data.get("meta", {})
                and (state != "climb" or ("cy" in data["meta"] and "hand_x" in data["meta"]))):
            for ln in data["log"]:
                log(ln)
            pool = dict(data["meta"])
            pool["size"] = QSize(*pool["size"])
            pool["frames"] = None          # картинки подгрузятся, только если понадобятся
            pool["_state"] = state
            pool["_folder"] = folder
            pool["_fp"] = fp
            return pool

    lines = []

    def log2(s):
        lines.append(s)
        log(s)

    pool = _load_pool_full(state, folder, log2)
    if pool is None:
        return None
    pool["n"] = len(pool["frames"])
    pool["_state"] = state
    pool["_folder"] = folder
    pool["_fp"] = fp
    if fp:
        meta = {k: v for k, v in pool.items() if k != "frames" and not k.startswith("_")}
        meta["size"] = (pool["size"].width(), pool["size"].height())
        _cache_write(path, {"key": fp, "meta": meta, "log": lines})
    return pool


def _pool_frames(pool):
    """Исходные (обрезанные) кадры анимации. Если пул пришёл из кэша —
    читает PNG сейчас (нужно только когда кэш спрайтов устарел)."""
    if pool.get("frames") is None:
        full = _load_pool_full(pool["_state"], pool["_folder"], lambda s: None)
        pool["frames"] = full["frames"] if full else []
    return pool["frames"]


class _SpriteSource:
    """Кадры одной анимации в сжатом виде. Готовый кадр на холсте собирается
    только в момент показа (это доли миллисекунды), последние SPRITE_LRU_FRAMES
    кадров держатся готовыми. Раньше заранее собирались ВСЕ кадры обоих
    направлений — это и съедало секунды при запуске и полтора гигабайта памяти."""

    def __init__(self, blobs, pw, ph, xs, ys, cw_px, ch_px, dpr):
        self.blobs = blobs
        self.pw, self.ph = pw, ph
        self.xs, self.ys = xs, ys
        self.cw, self.ch = cw_px, ch_px
        self.dpr = dpr
        self._ready = collections.OrderedDict()

    def __len__(self):
        return len(self.blobs)

    def get(self, idx: int, flip: bool) -> QPixmap:
        key = (idx, flip)
        pix = self._ready.get(key)
        if pix is not None:
            self._ready.move_to_end(key)
            return pix
        raw = zlib.decompress(self.blobs[idx])
        img = QImage(raw, self.pw, self.ph, self.pw * 4,
                     QImage.Format.Format_ARGB32_Premultiplied)
        canvas = QImage(self.cw, self.ch, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(0)
        p = QPainter(canvas)
        x, y = self.xs[idx], self.ys[idx]
        if flip:
            p.drawImage(self.cw - x - self.pw, y, img.mirrored(True, False))
        else:
            p.drawImage(x, y, img)
        p.end()
        pix = QPixmap.fromImage(canvas)
        pix.setDevicePixelRatio(self.dpr)
        self._ready[key] = pix
        while len(self._ready) > SPRITE_LRU_FRAMES:
            self._ready.popitem(last=False)
        return pix


class _SpriteList:
    """Ведёт себя как обычный список кадров (len, [i], if frames:), но кадры
    собираются по требованию из _SpriteSource."""

    def __init__(self, src: _SpriteSource, flip: bool):
        self._src = src
        self._flip = flip

    def __len__(self):
        return len(self._src)

    def __bool__(self):
        return len(self._src) > 0

    def __getitem__(self, i):
        n = len(self._src)
        if isinstance(i, slice):
            return [self[j] for j in range(*i.indices(n))]
        if i < 0:
            i += n
        if not 0 <= i < n:
            raise IndexError(i)
        return self._src.get(i, self._flip)

    def __iter__(self):
        for i in range(len(self._src)):
            yield self._src.get(i, self._flip)


def _remove_old_sprite_files(state: str, keep_path: str):
    """Удаляет устаревшие файлы кэша этой анимации (чтобы папка не росла)."""
    prefix = _cache_safe_name(state) + "_"
    pat = re.compile(re.escape(prefix) + r"[0-9a-f]{16}\.frames$")
    try:
        for n in os.listdir(SPRITE_CACHE_DIR):
            full = os.path.join(SPRITE_CACHE_DIR, n)
            if pat.match(n) and os.path.normcase(full) != os.path.normcase(keep_path):
                try:
                    os.remove(full)
                except OSError:
                    pass
    except OSError:
        pass


def render_layouts(pools, scales, dpr, log=None):
    """Раскладывает все анимации на ОДИН общий холст с общей линией пола.

    Все кадры одной анимации масштабируются в ОДИН и тот же размер и
    ставятся в ОДНУ и ту же точку, выровненную по пикселям экрана, —
    поэтому кадры не "дрожат" относительно друг друга.
    """
    half = 1.0
    up = 1.0
    for st, pool in pools.items():
        if pool is None:
            continue
        s = scales[st]
        half = max(half, pool["size"].width() * s / 2.0)
        if st == "climb":
            # кадры лазания сдвигаются, чтобы край у стенки был на месте
            half = max(half, pool["size"].width() * s / 2.0 + (max(pool["edges"]) - min(pool["edges"])) * s)
        up = max(up, pool["size"].height() * s)
        if st == "climb" and CLIMB_FLATTEN and pool.get("cy"):
            # кадры лазания поднимаются, чтобы убрать качание корпуса — нужен запас сверху
            up = max(up, (pool["size"].height() + max(pool["cy"]) - min(pool["cy"])) * s)

    canvas_w = 2 * int(math.ceil(half)) + 2 * CANVAS_PAD
    floor_y = CANVAS_PAD + int(math.ceil(up))
    canvas_h = floor_y + CANVAS_PAD

    cw_px = round(canvas_w * dpr)
    ch_px = round(canvas_h * dpr)
    floor_px = round(floor_y * dpr)

    sprites = {}
    for st in STATE_FOLDERS:
        pool = pools.get(st)
        normal, mirrored = [], []
        if pool is not None:
            s = scales[st]
            pw = max(1, round(pool["size"].width() * s * dpr))
            ph = max(1, round(pool["size"].height() * s * dpr))
            # Целые пиксели -> никакого субпиксельного дрожания
            x_px = (cw_px - pw) // 2
            y_px = floor_px - ph
            edges = pool.get("edges") or []
            edge_max = max(edges) if edges else 0.0
            dxs = []
            dys = []
            blobs = []
            flat = st in FLATTEN_VERTICAL_STATES
            uh = float(pool["size"].height())
            boxes_v = pool.get("boxes") or []
            climb_dy = None
            cyv = pool.get("cy") or []
            if st == "climb" and CLIMB_FLATTEN and cyv:
                mean_c = sum(cyv) / len(cyv)
                raw_dy = [mean_c - c for c in cyv]
                top_dy = max(raw_dy)
                # только поднимаем кадры (никогда не опускаем) — ноги не уйдут за холст
                climb_dy = [int(round((v - top_dy) * s * dpr)) for v in raw_dy]

            # Готовые уменьшенные кадры — из кэша на диске, если он подходит
            fp = pool.get("_fp")
            cpath = ckey = None
            cached = None
            if fp:
                ckey = hashlib.sha1(
                    f"{fp}|{st}|{pw}|{ph}|{s:.6f}|{dpr:.4f}|{flat}|v{SPRITE_CACHE_VERSION}|c{CLIMB_ALGO_VERSION}"
                    .encode("utf-8") + (b"|cf1" if climb_dy is not None else b"")
                ).hexdigest()[:16]
                cpath = os.path.join(SPRITE_CACHE_DIR, f"{_cache_safe_name(st)}_{ckey}.frames")
                cached = _cache_read(cpath, ckey)

            if cached is not None:
                dxs = list(cached["dx"])
                dys = list(cached["dy"])
                blobs = cached["blobs"]
                if log:
                    log(f"[кэш {st}] готовые кадры взяты из _sprite_cache ({len(blobs)} шт.)")
            else:
                for fi, img in enumerate(_pool_frames(pool)):
                    dy = 0
                    if flat and fi < len(boxes_v):
                        # опускаем кадр так, чтобы низ фигуры стоял на линии пола
                        dy = int(round((uh - boxes_v[fi][3]) * s * dpr))
                    if climb_dy is not None and fi < len(climb_dy):
                        dy = climb_dy[fi]
                    dx = 0
                    if st == "climb" and fi < len(edges):
                        # ставим каждый кадр так, чтобы дальняя к стенке точка
                        # тела была всегда в одном и том же месте
                        dx = int(round((edge_max - edges[fi]) * s * dpr))
                    dxs.append(dx)
                    dys.append(dy)
                    scaled = img.scaled(
                        pw, ph,
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    ).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                    blobs.append(zlib.compress(image_bytes(scaled), 3))
                if cpath and blobs:
                    _cache_write(cpath, {"key": ckey, "dx": dxs, "dy": dys, "blobs": blobs})
                    _remove_old_sprite_files(st, cpath)
                if log:
                    log(f"[кэш {st}] кадры посчитаны заново и сохранены ({len(blobs)} шт.)")
                if pool.get("_folder"):
                    pool["frames"] = None   # исходники больше не нужны — освобождаем память

            if blobs:
                src = _SpriteSource(
                    blobs, pw, ph,
                    [x_px + dx for dx in dxs], [y_px + dy for dy in dys],
                    cw_px, ch_px, dpr,
                )
                normal = _SpriteList(src, False)
                mirrored = _SpriteList(src, True)

            # Где на экране фигура в каждом кадре (в логических px):
            #   fx_off — центр фигуры по горизонтали относительно центра холста
            #            (для НЕзеркального кадра; у зеркального знак меняется)
            #   lift   — на сколько низ фигуры выше линии пола
            #   top    — на сколько верх фигуры (руки/голова) выше линии пола
            uw = float(pool["size"].width())
            fx_off, lift, top = [], [], []
            for fi, (bl, bt, br, bb_) in enumerate(pool.get("boxes") or []):
                dx_log = (dxs[fi] / dpr) if fi < len(dxs) else 0.0
                dy_log = (dys[fi] / dpr) if fi < len(dys) else 0.0
                fx_off.append(((bl + br) / 2.0 - uw / 2.0) * s + dx_log)
                if flat:
                    lift.append(0.0)
                    top.append((bb_ - bt) * s)
                else:
                    lift.append((uh - bb_) * s - dy_log)
                    top.append((uh - bt) * s - dy_log)
            pool["fx_off"] = fx_off
            pool["lift"] = lift
            pool["top"] = top
            # Где руки в кадре (для верёвки): по горизонтали от центра холста (для НЕзеркального кадра),
            # по вертикали — на сколько выше линии пола
            hxs, hys = pool.get("hand_x") or [], pool.get("hand_y") or []
            if st == "climb" and hxs and hys:
                h_off, h_up = [], []
                for fi in range(min(len(hxs), len(dxs), len(dys))):
                    h_off.append((hxs[fi] - uw / 2.0) * s + dxs[fi] / dpr)
                    h_up.append((uh - hys[fi]) * s - dys[fi] / dpr)
                pool["hand_off"] = h_off
                pool["hand_up"] = h_up
            # Как далеко вперёд (в сторону, куда смотрит питомец) фигура
            # достаёт от центра холста в самом "длинном" кадре — удар, выпад.
            # Кадры смотрят влево, зеркальные вправо, поэтому "вперёд" всегда
            # равно расстоянию от центра до левого края фигуры в обычном кадре.
            boxes_ = pool.get("boxes") or []
            pool["reach"] = max([(uw / 2.0 - bl) * s for bl, _, _, _ in boxes_] or [0.0])
            pool["fwd"] = [(uw / 2.0 - bl) * s for bl, _, _, _ in boxes_]   # по кадрам: где кулак — момент удара
        sprites[st] = (normal, mirrored)
        if st == "climb" and pool is not None:
            # расстояние от центра холста до точки, которой он касается стенки (руки)
            pool["wall_dist"] = (cw_px / 2.0 - (x_px + edge_max * s * dpr)) / dpr

    return sprites, canvas_w, canvas_h, float(canvas_h - floor_y)
