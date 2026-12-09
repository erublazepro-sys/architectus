# -*- coding: utf-8 -*-
# Architectus — загрузка и рендер 3D-моделей
# Copyright (C) 2026 erublazepro
# SPDX-License-Identifier: GPL-3.0-or-later
"""
model3d.py — загрузка 3D-моделей и быстрый программный рендер (только numpy, без OpenGL).

Используется окошком буфера в main.py: перетащил модель на питомца — она лежит в буфере,
открыл — крутишь мышью, колесо — масштаб.

Форматы «из коробки» (без доп. библиотек): .glb .gltf .obj .fbx (бинарный) .stl .ply .off
Если установлен trimesh (pip install trimesh), дополнительно открываются .dae .3mf и т.п.

Нужно: pip install numpy
"""
import base64
import json
import math
import os
import re
import struct
import zlib

import numpy as np

NATIVE_EXTS = (".glb", ".gltf", ".obj", ".fbx", ".stl", ".ply", ".off")
TRIMESH_EXTS = (".dae", ".3mf", ".x3d", ".xyz")
MODEL_EXTS = NATIVE_EXTS + TRIMESH_EXTS

MAX_TRIS = 600000          # больше — берём каждый k-й треугольник
DEFAULT_COLOR = (0.76, 0.79, 0.85)
TEX_MAX = 1024             # текстуры больше уменьшаются до этой стороны


# ----------------------------------------------------------------------------
# Модель в памяти
# ----------------------------------------------------------------------------
class Mesh:
    """Треугольники «по углам»: у каждого угла своя позиция / нормаль / uv / цвет.
    P   (M,3,3) позиции, центр в нуле, радиус описанной сферы = 1
    N   (M,3,3) нормали
    UV  (M,3,2) или None   (v считается сверху вниз, как в glTF)
    C   (M,3,3) или None   цвета вершин (множитель)
    base (M,3)  цвет материала
    tex  (M,)   номер текстуры или -1
    textures    список (массив RGBA uint8, alpha_cut)"""

    def __init__(self, P, N=None, UV=None, C=None, base=None, tex=None, textures=None):
        self.P = np.ascontiguousarray(P, dtype=np.float32)
        self.N = N
        self.UV = UV
        self.C = C
        m = len(self.P)
        self.base = base if base is not None else np.tile(np.array(DEFAULT_COLOR, np.float32), (m, 1))
        self.tex = tex if tex is not None else np.full(m, -1, np.int16)
        self.textures = textures or []

    @property
    def count(self):
        return len(self.P)


def _face_normals(P):
    return np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])


def _smooth_normals(P, crease_cos=0.70):
    """Нормали, если в файле их нет: сглаживаем, но острые рёбра (угол > ~45°) оставляем острыми."""
    m = len(P)
    fn = _face_normals(P).astype(np.float64)
    ln = np.linalg.norm(fn, axis=1)
    fnn = fn / np.maximum(ln, 1e-12)[:, None]
    flat = np.repeat(fnn[:, None, :], 3, axis=1)
    if m > 1500000:
        return flat.astype(np.float32)
    ext = float(np.abs(P).max()) or 1.0
    q = 4.0e5 / ext
    ints = np.round(P.reshape(-1, 3) * q).astype(np.int64) + (1 << 19)
    key = (ints[:, 0] << 40) | (ints[:, 1] << 20) | ints[:, 2]     # точный ключ, без коллизий
    _, inv = np.unique(key, return_inverse=True)
    inv = inv.reshape(-1)
    nu = int(inv.max()) + 1
    fnr = np.repeat(fn, 3, axis=0)            # без нормировки: чем больше грань, тем больше вес
    acc = np.stack([np.bincount(inv, weights=fnr[:, c], minlength=nu) for c in range(3)], axis=1)
    sm = acc[inv]
    sm /= np.maximum(np.linalg.norm(sm, axis=1), 1e-12)[:, None]
    sm = sm.reshape(m, 3, 3)
    dot = (sm * fnn[:, None, :]).sum(axis=2)
    out = np.where((dot > crease_cos)[:, :, None], sm, flat)
    return out.astype(np.float32)


def _z_up_to_y_up(a):
    out = np.empty_like(a)
    out[..., 0] = a[..., 0]
    out[..., 1] = a[..., 2]
    out[..., 2] = -a[..., 1]
    return out


def _finalize(P, N=None, UV=None, C=None, base=None, tex=None, textures=None, z_up=False):
    P = np.asarray(P, dtype=np.float32).reshape(-1, 3, 3)
    m = len(P)
    if m == 0:
        raise ValueError("в модели нет треугольников")
    ok = np.isfinite(P).all(axis=(1, 2))
    if not ok.all():
        sel = np.nonzero(ok)[0]
        P = P[sel]
        N = N[sel] if N is not None else None
        UV = UV[sel] if UV is not None else None
        C = C[sel] if C is not None else None
        base = base[sel] if base is not None else None
        tex = tex[sel] if tex is not None else None
        m = len(P)
        if m == 0:
            raise ValueError("в модели нет треугольников")
    if m > MAX_TRIS:
        step = int(math.ceil(m / float(MAX_TRIS)))
        sel = np.arange(0, m, step)
        P = P[sel]
        N = N[sel] if N is not None else None
        UV = UV[sel] if UV is not None else None
        C = C[sel] if C is not None else None
        base = base[sel] if base is not None else None
        tex = tex[sel] if tex is not None else None
        m = len(P)
    if N is None:
        N = _smooth_normals(P)
    else:
        N = np.asarray(N, dtype=np.float32).reshape(-1, 3, 3)
        ln = np.linalg.norm(N, axis=2)
        bad = (ln < 1e-6) | ~np.isfinite(ln)
        if bad.any():
            fnn = _face_normals(P)
            fnn = fnn / np.maximum(np.linalg.norm(fnn, axis=1), 1e-12)[:, None]
            N = np.where(bad[:, :, None], fnn[:, None, :], N)
            ln = np.linalg.norm(N, axis=2)
        N = (N / np.maximum(ln, 1e-12)[:, :, None]).astype(np.float32)
    if z_up:
        P = _z_up_to_y_up(P)
        N = _z_up_to_y_up(N)
    flat = P.reshape(-1, 3)
    lo, hi = flat.min(axis=0), flat.max(axis=0)
    center = (lo + hi) / 2.0
    rad = float(np.linalg.norm(hi - lo)) / 2.0
    if rad < 1e-12:
        rad = 1.0
    P = ((P - center) / rad).astype(np.float32)
    return Mesh(P, N.astype(np.float32),
                None if UV is None else np.asarray(UV, np.float32).reshape(-1, 3, 2),
                None if C is None else np.asarray(C, np.float32).reshape(-1, 3, 3),
                None if base is None else np.asarray(base, np.float32).reshape(-1, 3),
                None if tex is None else np.asarray(tex, np.int16).reshape(-1),
                textures)


# ----------------------------------------------------------------------------
# Картинки-текстуры (декодирует Qt, он и так есть в программе)
# ----------------------------------------------------------------------------
def _decode_image(data):
    """байты картинки -> массив (h, w, 4) uint8 или None"""
    try:
        from PyQt6.QtGui import QImage
        img = QImage.fromData(bytes(data))
        if img.isNull():
            return None
        if max(img.width(), img.height()) > TEX_MAX:
            from PyQt6.QtCore import Qt
            img = img.scaled(TEX_MAX, TEX_MAX, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        img = img.convertToFormat(QImage.Format.Format_RGBA8888)
        w, h = img.width(), img.height()
        bpl = img.bytesPerLine()
        buf = np.frombuffer(img.constBits().asstring(bpl * h), np.uint8).reshape(h, bpl)
        return buf[:, :w * 4].reshape(h, w, 4).copy()
    except Exception:  # noqa: BLE001
        return None


def _read_file(path):
    with open(path, "rb") as f:
        return f.read()


def _find_file(base_dir, names):
    """Ищем файл текстуры рядом с моделью (по полному/относительному имени, потом по одному имени файла)."""
    for n in names:
        if not n:
            continue
        n = n.replace("\\", "/")
        for cand in (n, os.path.join(base_dir, n), os.path.join(base_dir, os.path.basename(n))):
            if os.path.isfile(cand):
                return cand
    for n in names:
        if not n:
            continue
        b = os.path.basename(n.replace("\\", "/")).lower()
        for sub in ("", "textures", "texture", "tex", "maps", "images", "Textures"):
            d = os.path.join(base_dir, sub)
            if os.path.isdir(d):
                try:
                    for fn in os.listdir(d):
                        if fn.lower() == b:
                            return os.path.join(d, fn)
                except OSError:
                    pass
    return None


# ----------------------------------------------------------------------------
# OBJ (+ MTL)
# ----------------------------------------------------------------------------
def _parse_mtl(path):
    mats = {}
    cur = None
    try:
        text = _read_file(path).decode("utf-8", "replace")
    except OSError:
        return mats
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) < 2:
            continue
        key, val = parts[0].lower(), parts[1].strip()
        if key == "newmtl":
            cur = mats.setdefault(val, {"kd": (1.0, 1.0, 1.0), "map": None})
        elif cur is not None and key == "kd":
            try:
                v = [float(x) for x in val.split()[:3]]
                if len(v) == 3:
                    cur["kd"] = tuple(v)
            except ValueError:
                pass
        elif cur is not None and key == "map_kd":
            cur["map"] = val.split()[-1] if val.split() else None
    return mats


def _load_obj(path):
    text = _read_file(path).decode("utf-8", "replace")
    v, vt, vn, vc = [], [], [], []
    corners = []          # (vi, ti, ni) для каждого угла треугольника
    tri_mat = []
    mat_names = []
    cur_mat = -1
    mtl_files = []
    has_vc = False
    for line in text.splitlines():
        if not line or line[0] == "#":
            continue
        if line.startswith("v "):
            p = line.split()
            try:
                v.append((float(p[1]), float(p[2]), float(p[3])))
            except (ValueError, IndexError):
                continue
            if len(p) >= 7:
                try:
                    vc.append((float(p[4]), float(p[5]), float(p[6])))
                    has_vc = True
                except ValueError:
                    vc.append((1.0, 1.0, 1.0))
            else:
                vc.append((1.0, 1.0, 1.0))
        elif line.startswith("vt "):
            p = line.split()
            try:
                vt.append((float(p[1]), float(p[2])))
            except (ValueError, IndexError):
                vt.append((0.0, 0.0))
        elif line.startswith("vn "):
            p = line.split()
            try:
                vn.append((float(p[1]), float(p[2]), float(p[3])))
            except (ValueError, IndexError):
                vn.append((0.0, 0.0, 1.0))
        elif line.startswith("f "):
            idx = []
            for tok in line.split()[1:]:
                a = tok.split("/")
                try:
                    vi = int(a[0])
                    ti = int(a[1]) if len(a) > 1 and a[1] else 0
                    ni = int(a[2]) if len(a) > 2 and a[2] else 0
                except ValueError:
                    continue
                vi = vi - 1 if vi > 0 else len(v) + vi
                ti = ti - 1 if ti > 0 else (len(vt) + ti if ti < 0 else -1)
                ni = ni - 1 if ni > 0 else (len(vn) + ni if ni < 0 else -1)
                idx.append((vi, ti, ni))
            for k in range(1, len(idx) - 1):
                corners.append(idx[0])
                corners.append(idx[k])
                corners.append(idx[k + 1])
                tri_mat.append(cur_mat)
        elif line.startswith("usemtl"):
            name = line[6:].strip()
            if name not in mat_names:
                mat_names.append(name)
            cur_mat = mat_names.index(name)
        elif line.startswith("mtllib"):
            mtl_files.append(line[6:].strip())
    if not corners:
        raise ValueError("в OBJ нет граней")
    base_dir = os.path.dirname(path)
    mats = {}
    for mf in mtl_files:
        fp = _find_file(base_dir, [mf])
        if fp:
            mats.update(_parse_mtl(fp))
    cor = np.array(corners, dtype=np.int64).reshape(-1, 3, 3)
    varr = np.array(v, dtype=np.float32)
    vi = np.clip(cor[:, :, 0], 0, len(varr) - 1)
    P = varr[vi]
    N = None
    if vn and (cor[:, :, 2] >= 0).all():
        narr = np.array(vn, dtype=np.float32)
        N = narr[np.clip(cor[:, :, 2], 0, len(narr) - 1)]
    UV = None
    if vt and (cor[:, :, 1] >= 0).all():
        uarr = np.array(vt, dtype=np.float32)
        UV = uarr[np.clip(cor[:, :, 1], 0, len(uarr) - 1)].copy()
        UV[..., 1] = 1.0 - UV[..., 1]
    C = None
    if has_vc:
        C = np.array(vc, dtype=np.float32)[vi]
    tm = np.array(tri_mat, dtype=np.int64)
    base = np.tile(np.array(DEFAULT_COLOR, np.float32), (len(P), 1))
    tex = np.full(len(P), -1, np.int16)
    textures = []
    for i, name in enumerate(mat_names):
        mt = mats.get(name)
        if not mt:
            continue
        sel = tm == i
        if not sel.any():
            continue
        base[sel] = np.array(mt["kd"], np.float32)
        if mt["map"] and UV is not None:
            fp = _find_file(base_dir, [mt["map"]])
            if fp:
                arr = _decode_image(_read_file(fp))
                if arr is not None:
                    textures.append((arr, False))
                    tex[sel] = len(textures) - 1
                    base[sel] = 1.0
    return _finalize(P, N, UV, C, base, tex, textures)


# ----------------------------------------------------------------------------
# STL / PLY / OFF
# ----------------------------------------------------------------------------
def _load_stl(path):
    data = _read_file(path)
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if 84 + n * 50 == len(data):
            dt = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
            arr = np.frombuffer(data, dt, n, 84)
            return _finalize(arr["v"].copy(), None, z_up=True)
    text = data.decode("utf-8", "replace")
    nums = re.findall(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)", text)
    if not nums:
        raise ValueError("не похоже на STL")
    P = np.array(nums, dtype=np.float32).reshape(-1, 3, 3)
    return _finalize(P, None, z_up=True)


_PLY_TYPES = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2",
              "ushort": "u2", "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
              "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}


def _load_ply(path):
    data = _read_file(path)
    end = data.find(b"end_header")
    if end < 0:
        raise ValueError("не похоже на PLY")
    nl = data.find(b"\n", end)
    header = data[:end].decode("latin1").replace("\r", "").split("\n")
    body = nl + 1
    fmt = "ascii"
    elements = []
    for line in header:
        p = line.split()
        if not p:
            continue
        if p[0] == "format":
            fmt = p[1]
        elif p[0] == "element":
            elements.append({"name": p[1], "count": int(p[2]), "props": []})
        elif p[0] == "property" and elements:
            if p[1] == "list":
                elements[-1]["props"].append(("list", p[4], p[2], p[3]))
            else:
                elements[-1]["props"].append(("scalar", p[2], p[1]))
    endian = ">" if fmt == "binary_big_endian" else "<"
    verts = faces = None
    vnames = []
    pos = body
    if fmt == "ascii":
        lines = data[body:].decode("latin1").split("\n")
        li = 0
        for el in elements:
            if el["name"] == "vertex":
                rows = []
                for _ in range(el["count"]):
                    rows.append(lines[li].split())
                    li += 1
                verts = np.array(rows, dtype=np.float64)
                vnames = [p[1] for p in el["props"]]
            elif el["name"] == "face":
                fl = []
                for _ in range(el["count"]):
                    t = lines[li].split()
                    li += 1
                    n = int(t[0])
                    ids = [int(x) for x in t[1:1 + n]]
                    for k in range(1, n - 1):
                        fl.append((ids[0], ids[k], ids[k + 1]))
                faces = np.array(fl, dtype=np.int64)
            else:
                li += el["count"]
    else:
        for el in elements:
            if el["name"] == "vertex" and all(p[0] == "scalar" for p in el["props"]):
                dt = np.dtype([(p[1], endian + _PLY_TYPES[p[2]]) for p in el["props"]])
                arr = np.frombuffer(data, dt, el["count"], pos)
                pos += dt.itemsize * el["count"]
                verts = np.stack([arr[nm].astype(np.float64) for nm in dt.names], axis=1)
                vnames = list(dt.names)
            elif el["name"] == "face" and len(el["props"]) >= 1 and el["props"][0][0] == "list":
                lp = el["props"][0]
                ct, it = endian + _PLY_TYPES[lp[2]], endian + _PLY_TYPES[lp[3]]
                if len(el["props"]) == 1:
                    try:
                        dt = np.dtype([("n", ct), ("i", it, 3)])
                        arr = np.frombuffer(data, dt, el["count"], pos)
                        if (arr["n"] == 3).all():
                            faces = arr["i"].astype(np.int64)
                            pos += dt.itemsize * el["count"]
                            continue
                    except ValueError:
                        pass
                # медленный путь: грани разной длины
                fl = []
                csz, isz = np.dtype(ct).itemsize, np.dtype(it).itemsize
                for _ in range(el["count"]):
                    n = int(np.frombuffer(data, ct, 1, pos)[0])
                    pos += csz
                    ids = np.frombuffer(data, it, n, pos).astype(np.int64)
                    pos += isz * n
                    for k in range(1, n - 1):
                        fl.append((ids[0], ids[k], ids[k + 1]))
                    for p in el["props"][1:]:
                        if p[0] == "scalar":
                            pos += np.dtype(_PLY_TYPES[p[2]]).itemsize
                faces = np.array(fl, dtype=np.int64)
            else:
                break
    if verts is None or faces is None or len(faces) == 0:
        raise ValueError("в PLY нет граней")
    xyz = verts[:, [vnames.index("x"), vnames.index("y"), vnames.index("z")]].astype(np.float32)
    P = xyz[faces]
    N = None
    if all(k in vnames for k in ("nx", "ny", "nz")):
        nn = verts[:, [vnames.index("nx"), vnames.index("ny"), vnames.index("nz")]].astype(np.float32)
        N = nn[faces]
    C = None
    if all(k in vnames for k in ("red", "green", "blue")):
        cc = verts[:, [vnames.index("red"), vnames.index("green"), vnames.index("blue")]].astype(np.float32)
        if cc.max() > 1.5:
            cc = cc / 255.0
        C = cc[faces]
    return _finalize(P, N, None, C, z_up=True)


def _load_off(path):
    text = _read_file(path).decode("utf-8", "replace").split()
    if not text or not text[0].startswith("OFF"):
        raise ValueError("не похоже на OFF")
    head = text[0]
    k = 1
    if head != "OFF":                     # «OFF123 456 0» слепилось
        text.insert(1, head[3:])
        k = 1
    nv, nf = int(text[k]), int(text[k + 1])
    k += 3
    v = np.array(text[k:k + nv * 3], dtype=np.float32).reshape(nv, 3)
    k += nv * 3
    fl = []
    for _ in range(nf):
        n = int(text[k])
        ids = [int(x) for x in text[k + 1:k + 1 + n]]
        k += 1 + n
        for j in range(1, n - 1):
            fl.append((ids[0], ids[j], ids[j + 1]))
    return _finalize(v[np.array(fl)], None, z_up=True)


# ----------------------------------------------------------------------------
# glTF / GLB
# ----------------------------------------------------------------------------
_GL_DT = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_GL_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


def _quat_matrix(q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _load_gltf(path):
    data = _read_file(path)
    base_dir = os.path.dirname(path)
    glb_bin = None
    if data[:4] == b"glTF":
        length = struct.unpack_from("<I", data, 8)[0]
        pos = 12
        js = None
        while pos + 8 <= min(length, len(data)):
            clen, ctype = struct.unpack_from("<II", data, pos)
            chunk = data[pos + 8:pos + 8 + clen]
            if ctype == 0x4E4F534A:
                js = json.loads(chunk.decode("utf-8"))
            elif ctype == 0x004E4942 and glb_bin is None:
                glb_bin = chunk
            pos += 8 + clen
        if js is None:
            raise ValueError("в GLB нет JSON-части")
    else:
        js = json.loads(data.decode("utf-8-sig"))
    if "KHR_draco_mesh_compression" in (js.get("extensionsRequired") or []):
        raise ValueError("модель сжата Draco — экспортируй без сжатия")
    buffers = []
    for b in js.get("buffers", []):
        uri = b.get("uri")
        if uri is None:
            buffers.append(glb_bin or b"")
        elif uri.startswith("data:"):
            buffers.append(base64.b64decode(uri.split(",", 1)[1]))
        else:
            fp = _find_file(base_dir, [urllib_unquote(uri)])
            buffers.append(_read_file(fp) if fp else b"")
    views = js.get("bufferViews", [])
    accs = js.get("accessors", [])

    def accessor(i):
        a = accs[i]
        nc = _GL_NC[a["type"]]
        dt = np.dtype(_GL_DT[a["componentType"]])
        count = a["count"]
        if "bufferView" not in a:
            return np.zeros((count, nc), np.float32)
        bv = views[a["bufferView"]]
        buf = buffers[bv.get("buffer", 0)]
        off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        stride = bv.get("byteStride") or nc * dt.itemsize
        arr = np.ndarray(shape=(count, nc), dtype=dt, buffer=buf, offset=off, strides=(stride, dt.itemsize))
        if a.get("normalized") and dt.kind in "iu":
            mx = {("i", 1): 127.0, ("u", 1): 255.0, ("i", 2): 32767.0, ("u", 2): 65535.0}.get((dt.kind, dt.itemsize), 1.0)
            arr = np.maximum(arr.astype(np.float32) / mx, -1.0)
        else:
            arr = arr.copy()
        return arr

    # --- текстуры и материалы
    tex_cache = {}
    textures = []

    def get_texture(ti, alpha_cut):
        key = (ti, alpha_cut)
        if key in tex_cache:
            return tex_cache[key]
        res = -1
        try:
            src = js["textures"][ti].get("source")
            img = js["images"][src]
            raw = None
            if "bufferView" in img:
                bv = views[img["bufferView"]]
                buf = buffers[bv.get("buffer", 0)]
                o = bv.get("byteOffset", 0)
                raw = buf[o:o + bv["byteLength"]]
            elif img.get("uri", "").startswith("data:"):
                raw = base64.b64decode(img["uri"].split(",", 1)[1])
            elif img.get("uri"):
                fp = _find_file(base_dir, [urllib_unquote(img["uri"])])
                raw = _read_file(fp) if fp else None
            if raw:
                arr = _decode_image(raw)
                if arr is not None:
                    textures.append((arr, alpha_cut))
                    res = len(textures) - 1
        except Exception:  # noqa: BLE001
            res = -1
        tex_cache[key] = res
        return res

    mats = []
    for m in js.get("materials", []):
        pbr = m.get("pbrMetallicRoughness", {})
        bc = pbr.get("baseColorFactor", [1, 1, 1, 1])
        mode = m.get("alphaMode", "OPAQUE")
        t = pbr.get("baseColorTexture")
        mats.append({"color": tuple(bc[:3]), "tex": get_texture(t["index"], mode != "OPAQUE") if t else -1,
                     "uv": (t or {}).get("texCoord", 0)})

    # --- обход сцены
    nodes = js.get("nodes", [])
    scenes = js.get("scenes", [])
    if scenes:
        roots = scenes[js.get("scene", 0)].get("nodes", [])
    else:
        children = {c for n in nodes for c in n.get("children", [])}
        roots = [i for i in range(len(nodes)) if i not in children]
    if not nodes and js.get("meshes"):
        nodes = [{"mesh": i} for i in range(len(js["meshes"]))]
        roots = list(range(len(nodes)))
    parts = []
    stack = [(r, np.eye(4), 0) for r in roots]
    while stack:
        ni, parent, depth = stack.pop()
        if depth > 64 or ni >= len(nodes):
            continue
        nd = nodes[ni]
        if "matrix" in nd:
            local = np.array(nd["matrix"], dtype=np.float64).reshape(4, 4).T
        else:
            local = np.eye(4)
            t = nd.get("translation", [0, 0, 0])
            r = nd.get("rotation", [0, 0, 0, 1])
            s = nd.get("scale", [1, 1, 1])
            local[:3, :3] = _quat_matrix(r) * np.array(s)[None, :]
            local[:3, 3] = t
        world = parent @ local
        if "mesh" in nd:
            parts.append((nd["mesh"], world))
        for c in nd.get("children", []):
            stack.append((c, world, depth + 1))

    Ps, Ns, UVs, Cs, Bs, Ts = [], [], [], [], [], []
    any_n = any_uv = any_c = False
    for mi, world in parts:
        mesh = js["meshes"][mi]
        for prim in mesh.get("primitives", []):
            mode = prim.get("mode", 4)
            att = prim.get("attributes", {})
            if "POSITION" not in att or mode not in (4, 5, 6):
                continue
            pos = accessor(att["POSITION"]).astype(np.float64)
            if "indices" in prim:
                idx = accessor(prim["indices"]).reshape(-1).astype(np.int64)
            else:
                idx = np.arange(len(pos), dtype=np.int64)
            if mode == 5:
                k = np.arange(len(idx) - 2)
                tri = np.stack([idx[k], np.where(k % 2 == 0, idx[k + 1], idx[k + 2]),
                                np.where(k % 2 == 0, idx[k + 2], idx[k + 1])], axis=1)
            elif mode == 6:
                k = np.arange(1, len(idx) - 1)
                tri = np.stack([np.full(len(k), idx[0]), idx[k], idx[k + 1]], axis=1)
            else:
                tri = idx[:len(idx) // 3 * 3].reshape(-1, 3)
            if len(tri) == 0:
                continue
            m3 = world[:3, :3]
            P = (pos @ m3.T + world[:3, 3])[tri]
            N = None
            if "NORMAL" in att:
                nrm = accessor(att["NORMAL"]).astype(np.float64)
                try:
                    nm = np.linalg.inv(m3).T
                except np.linalg.LinAlgError:
                    nm = m3
                N = (nrm @ nm.T)[tri]
                any_n = True
            mat = mats[prim["material"]] if "material" in prim and prim["material"] < len(mats) else None
            uvk = "TEXCOORD_%d" % (mat["uv"] if mat else 0)
            if uvk not in att:
                uvk = "TEXCOORD_0"
            UV = None
            if uvk in att:
                UV = accessor(att[uvk]).astype(np.float32)[tri]
                any_uv = True
            C = None
            if "COLOR_0" in att:
                cc = accessor(att["COLOR_0"]).astype(np.float32)
                C = cc[:, :3][tri]
                any_c = True
            Ps.append(P)
            Ns.append(N)
            UVs.append(UV)
            Cs.append(C)
            col = mat["color"] if mat else DEFAULT_COLOR
            Bs.append(np.tile(np.array(col, np.float32), (len(tri), 1)))
            tx = mat["tex"] if mat else -1
            if UV is None:
                tx = -1
            Ts.append(np.full(len(tri), tx, np.int16))
    if not Ps:
        raise ValueError("в glTF нет треугольников")
    P = np.concatenate(Ps)
    N = None
    if any_n:
        fill = []
        for p, n in zip(Ps, Ns):
            if n is None:
                f = _face_normals(p.astype(np.float32))
                f = f / np.maximum(np.linalg.norm(f, axis=1), 1e-12)[:, None]
                n = np.repeat(f[:, None, :], 3, axis=1)
            fill.append(n)
        N = np.concatenate(fill)
    UV = np.concatenate([u if u is not None else np.zeros((len(p), 3, 2), np.float32) for p, u in zip(Ps, UVs)]) if any_uv else None
    C = np.concatenate([c if c is not None else np.ones((len(p), 3, 3), np.float32) for p, c in zip(Ps, Cs)]) if any_c else None
    return _finalize(P, N, UV, C, np.concatenate(Bs), np.concatenate(Ts), textures)


def urllib_unquote(s):
    from urllib.parse import unquote
    return unquote(s)


# ----------------------------------------------------------------------------
# FBX (бинарный)
# ----------------------------------------------------------------------------
_FBX_ARR = {"f": "<f4", "d": "<f8", "l": "<i8", "i": "<i4", "b": "u1"}


def _fbx_parse(data):
    if data[:18] != b"Kaydara FBX Binary":
        raise ValueError("текстовый (ASCII) FBX не поддерживается — сохрани как бинарный FBX")
    ver = struct.unpack_from("<I", data, 23)[0]
    big = ver >= 7500
    hsz = 25 if big else 13
    fmt = "<QQQB" if big else "<IIIB"
    n = len(data)

    def read_prop(p):
        t = chr(data[p])
        p += 1
        if t == "Y":
            return struct.unpack_from("<h", data, p)[0], p + 2
        if t == "C":
            return data[p], p + 1
        if t == "I":
            return struct.unpack_from("<i", data, p)[0], p + 4
        if t == "F":
            return struct.unpack_from("<f", data, p)[0], p + 4
        if t == "D":
            return struct.unpack_from("<d", data, p)[0], p + 8
        if t == "L":
            return struct.unpack_from("<q", data, p)[0], p + 8
        if t in _FBX_ARR:
            length, enc, clen = struct.unpack_from("<III", data, p)
            raw = data[p + 12:p + 12 + clen]
            if enc == 1:
                raw = zlib.decompress(raw)
            return np.frombuffer(raw, _FBX_ARR[t], length), p + 12 + clen
        if t == "S":
            ln = struct.unpack_from("<I", data, p)[0]
            return data[p + 4:p + 4 + ln].decode("utf-8", "replace"), p + 4 + ln
        if t == "R":
            ln = struct.unpack_from("<I", data, p)[0]
            return bytes(data[p + 4:p + 4 + ln]), p + 4 + ln
        raise ValueError("битый FBX")

    def read_record(pos):
        end, nprops, plen, nlen = struct.unpack_from(fmt, data, pos)
        if end == 0:
            return None, pos + hsz
        name = data[pos + hsz:pos + hsz + nlen].decode("latin1")
        p = pos + hsz + nlen
        props = []
        for _ in range(nprops):
            val, p = read_prop(p)
            props.append(val)
        p = pos + hsz + nlen + plen
        children = []
        while p < end:
            ch, p = read_record(p)
            if ch is None:
                break
            children.append(ch)
        return (name, props, children), end

    top = []
    pos = 27
    while pos + hsz <= n:
        rec, pos = read_record(pos)
        if rec is None:
            break
        top.append(rec)
    return top


def _fbx_child(node, name):
    for c in node[2]:
        if c[0] == name:
            return c
    return None


def _fbx_p70(node):
    out = {}
    pr = _fbx_child(node, "Properties70") or _fbx_child(node, "Properties60")
    if pr:
        for p in pr[2]:
            if p[0] == "P" and p[1]:
                out[p[1][0]] = p[1][4:]
    return out


def _rot_matrix(rx, ry, rz, order=0):
    def ax(a, i):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        m = np.eye(3)
        j, k = [(1, 2), (2, 0), (0, 1)][i]
        m[j, j] = c
        m[j, k] = -s
        m[k, j] = s
        m[k, k] = c
        return m
    mats = {0: ax(rx, 0), 1: ax(ry, 1), 2: ax(rz, 2)}
    seq = [(0, 1, 2), (0, 2, 1), (1, 2, 0), (1, 0, 2), (2, 0, 1), (2, 1, 0)][order if 0 <= order <= 5 else 0]
    m = np.eye(3)
    for a in seq:               # сначала первая ось, потом вторая, потом третья
        m = mats[a] @ m
    return m


def _fbx_local(props, prefix=""):
    def g(name, default):
        v = props.get(name)
        if v is None or len(v) < 3:
            return default
        try:
            return [float(v[0]), float(v[1]), float(v[2])]
        except (TypeError, ValueError):
            return default
    if prefix:
        t = g("GeometricTranslation", [0, 0, 0])
        r = g("GeometricRotation", [0, 0, 0])
        s = g("GeometricScaling", [1, 1, 1])
        order = 0
        pre = [0, 0, 0]
        post = [0, 0, 0]
    else:
        t = g("Lcl Translation", [0, 0, 0])
        r = g("Lcl Rotation", [0, 0, 0])
        s = g("Lcl Scaling", [1, 1, 1])
        pre = g("PreRotation", [0, 0, 0])
        post = g("PostRotation", [0, 0, 0])
        ov = props.get("RotationOrder")
        order = int(ov[0]) if ov else 0
    m = np.eye(4)
    rot = _rot_matrix(*pre) @ _rot_matrix(r[0], r[1], r[2], order) @ np.linalg.inv(_rot_matrix(*post))
    m[:3, :3] = rot @ np.diag(s)
    m[:3, 3] = t
    return m


def _fbx_layer(g, name, ncomp, tag, ctrl_idx, cor, poly_of, npoly_total):
    """Читает слой (нормали / uv / цвета) и раскладывает по углам треугольников. None, если слоя нет."""
    el = _fbx_child(g, name)
    if el is None:
        return None
    data = _fbx_child(el, tag)
    if data is None or not len(data[1]):
        return None
    arr = np.asarray(data[1][0], dtype=np.float64).reshape(-1, ncomp)
    ix = _fbx_child(el, tag + "Index")
    ix = np.asarray(ix[1][0], dtype=np.int64) if ix is not None and len(ix[1]) else None
    mp = (_fbx_child(el, "MappingInformationType") or (0, [""], 0))[1]
    mp = mp[0] if mp else ""
    if mp == "ByPolygonVertex":
        k = cor
    elif mp in ("ByVertice", "ByVertex"):
        k = ctrl_idx[cor]
    elif mp == "ByPolygon":
        k = np.repeat(poly_of[:, None], 3, axis=1)
    elif mp == "AllSame":
        k = np.zeros_like(cor)
    else:
        return None
    if ix is not None:
        k = ix[np.clip(k, 0, len(ix) - 1)]
    k = np.clip(k, 0, len(arr) - 1)
    return arr[k]


def _load_fbx(path):
    data = _read_file(path)
    top = _fbx_parse(data)
    base_dir = os.path.dirname(path)
    root = {c[0]: c for c in top}
    objects = {}
    for o in (root.get("Objects") or ("", [], []))[2]:
        if o[1] and isinstance(o[1][0], (int, np.integer)):
            objects[int(o[1][0])] = o
    parent_of = {}             # id -> родитель (OO)
    children_of = {}           # id -> [дети]
    op_links = []              # (child, parent, prop)
    for c in (root.get("Connections") or ("", [], []))[2]:
        p = c[1]
        if c[0] != "C" or len(p) < 3:
            continue
        child, parent = int(p[1]), int(p[2])
        if p[0] == "OO":
            parent_of.setdefault(child, parent)
            children_of.setdefault(parent, []).append(child)
        elif p[0] == "OP" and len(p) >= 4:
            op_links.append((child, parent, str(p[3])))
    # ось «вверх»
    up = 1
    gs = root.get("GlobalSettings")
    if gs:
        v = _fbx_p70(gs).get("UpAxis")
        if v:
            up = int(v[0])

    # --- материалы и текстуры
    tex_cache = {}
    textures = []

    def texture_for_material(mid):
        for child, parent, prop in op_links:
            if parent != mid:
                continue
            pl = prop.lower()
            if "diffuse" in pl or "base" in pl or "color" in pl:
                tnode = objects.get(child)
                if tnode is None or tnode[0] != "Texture":
                    continue
                if child in tex_cache:
                    return tex_cache[child]
                res = -1
                try:
                    raw = None
                    names = []
                    for vid in children_of.get(child, []):
                        vn = objects.get(vid)
                        if vn is not None and vn[0] == "Video":
                            cont = _fbx_child(vn, "Content")
                            if cont is not None and cont[1] and isinstance(cont[1][0], bytes) and len(cont[1][0]) > 16:
                                raw = cont[1][0]
                            for nm in ("RelativeFilename", "Filename", "FileName"):
                                f = _fbx_child(vn, nm)
                                if f is not None and f[1]:
                                    names.append(str(f[1][0]))
                    for nm in ("RelativeFilename", "FileName", "Filename"):
                        f = _fbx_child(tnode, nm)
                        if f is not None and f[1]:
                            names.append(str(f[1][0]))
                    if raw is None:
                        fp = _find_file(base_dir, names)
                        raw = _read_file(fp) if fp else None
                    if raw:
                        arr = _decode_image(raw)
                        if arr is not None:
                            textures.append((arr, False))
                            res = len(textures) - 1
                except Exception:  # noqa: BLE001
                    res = -1
                tex_cache[child] = res
                return res
        return -1

    mat_info = {}
    for oid, o in objects.items():
        if o[0] == "Material":
            pr = _fbx_p70(o)
            col = pr.get("DiffuseColor") or pr.get("Diffuse") or pr.get("BaseColor")
            try:
                color = tuple(float(x) for x in col[:3]) if col and len(col) >= 3 else DEFAULT_COLOR
            except (TypeError, ValueError):
                color = DEFAULT_COLOR
            mat_info[oid] = {"color": color, "tex": texture_for_material(oid)}

    # --- мировые матрицы моделей
    models = {oid: o for oid, o in objects.items() if o[0] == "Model"}
    world_cache = {}

    def world(mid, depth=0):
        if mid in world_cache:
            return world_cache[mid]
        o = models.get(mid)
        if o is None or depth > 64:
            return np.eye(4)
        loc = _fbx_local(_fbx_p70(o))
        par = parent_of.get(mid)
        w = (world(par, depth + 1) if par in models else np.eye(4)) @ loc
        world_cache[mid] = w
        return w

    Ps, Ns, UVs, Cs, Bs, Ts = [], [], [], [], [], []
    for gid, g in objects.items():
        if g[0] != "Geometry" or len(g[1]) < 3 or g[1][2] != "Mesh":
            continue
        verts = _fbx_child(g, "Vertices")
        pvi = _fbx_child(g, "PolygonVertexIndex")
        if verts is None or pvi is None:
            continue
        V = np.asarray(verts[1][0], dtype=np.float64).reshape(-1, 3)
        raw = np.asarray(pvi[1][0], dtype=np.int64)
        ends = np.nonzero(raw < 0)[0]
        if len(ends) == 0:
            continue
        starts = np.concatenate([[0], ends[:-1] + 1])
        lens = ends - starts + 1
        idx = np.where(raw < 0, ~raw, raw)
        nt = np.maximum(lens - 2, 0)
        total = int(nt.sum())
        if total == 0:
            continue
        poly_of = np.repeat(np.arange(len(lens)), nt)
        first = np.cumsum(nt) - nt
        j = np.arange(total) - np.repeat(first, nt)
        c0 = starts[poly_of]
        cor = np.stack([c0, c0 + j + 1, c0 + j + 2], axis=1)
        P = V[np.clip(idx[cor], 0, len(V) - 1)]
        N = _fbx_layer(g, "LayerElementNormal", 3, "Normals", idx, cor, poly_of, len(raw))
        UV = _fbx_layer(g, "LayerElementUV", 2, "UV", idx, cor, poly_of, len(raw))
        if UV is not None:
            UV = UV.copy()
            UV[..., 1] = 1.0 - UV[..., 1]
        C = _fbx_layer(g, "LayerElementColor", 4, "Colors", idx, cor, poly_of, len(raw))
        if C is not None:
            C = C[..., :3]
        # материал на треугольник
        mats_of_model = []
        owner = None
        for parent, kids in children_of.items():
            if gid in kids and parent in models:
                owner = parent
                break
        if owner is not None:
            mats_of_model = [k for k in children_of.get(owner, []) if k in mat_info]
        tri_mat = np.zeros(total, np.int64)
        lm = _fbx_child(g, "LayerElementMaterial")
        if lm is not None:
            mm = _fbx_child(lm, "Materials")
            mp = (_fbx_child(lm, "MappingInformationType") or (0, [""], 0))[1]
            mp = mp[0] if mp else ""
            if mm is not None and len(mm[1]) and mp == "ByPolygon":
                marr = np.asarray(mm[1][0], dtype=np.int64)
                tri_mat = marr[np.clip(poly_of, 0, len(marr) - 1)]
        base = np.tile(np.array(DEFAULT_COLOR, np.float32), (total, 1))
        tex = np.full(total, -1, np.int16)
        for si in np.unique(tri_mat):
            if 0 <= si < len(mats_of_model):
                mi = mat_info[mats_of_model[int(si)]]
                sel = tri_mat == si
                base[sel] = np.array(mi["color"], np.float32)
                if mi["tex"] >= 0 and UV is not None:
                    tex[sel] = mi["tex"]
                    base[sel] = 1.0
        # преобразование в мировые координаты
        w = world(owner) if owner is not None else np.eye(4)
        if owner is not None:
            w = w @ _fbx_local(_fbx_p70(models[owner]), prefix="g")
        m3 = w[:3, :3]
        P = P @ m3.T + w[:3, 3]
        if N is not None:
            try:
                nm = np.linalg.inv(m3).T
            except np.linalg.LinAlgError:
                nm = m3
            N = N @ nm.T
        if np.linalg.det(m3) < 0:             # зеркальный масштаб — переворачиваем порядок вершин
            P = P[:, [0, 2, 1]]
            if N is not None:
                N = N[:, [0, 2, 1]]
            if UV is not None:
                UV = UV[:, [0, 2, 1]]
            if C is not None:
                C = C[:, [0, 2, 1]]
        Ps.append(P)
        Ns.append(N)
        UVs.append(UV)
        Cs.append(C)
        Bs.append(base)
        Ts.append(tex)
    if not Ps:
        raise ValueError("в FBX нет полигональных моделей")
    P = np.concatenate(Ps)
    any_n = any(n is not None for n in Ns)
    N = None
    if any_n:
        fill = []
        for p, n in zip(Ps, Ns):
            if n is None:
                f = _face_normals(p.astype(np.float32))
                f = f / np.maximum(np.linalg.norm(f, axis=1), 1e-12)[:, None]
                n = np.repeat(f[:, None, :], 3, axis=1)
            fill.append(n)
        N = np.concatenate(fill)
    UV = None
    if any(u is not None for u in UVs):
        UV = np.concatenate([u if u is not None else np.zeros((len(p), 3, 2)) for p, u in zip(Ps, UVs)])
    C = None
    if any(c is not None for c in Cs):
        C = np.concatenate([c if c is not None else np.ones((len(p), 3, 3)) for p, c in zip(Ps, Cs)])
    return _finalize(P, N, UV, C, np.concatenate(Bs), np.concatenate(Ts), textures, z_up=(up == 2))


# ----------------------------------------------------------------------------
# Остальные форматы — через trimesh, если он установлен
# ----------------------------------------------------------------------------
def _load_trimesh(path):
    try:
        import trimesh
    except ImportError:
        raise ValueError("для этого формата нужна библиотека trimesh:  pip install trimesh")
    sc = trimesh.load(path, force="scene")
    geoms = [g for g in sc.dump() if hasattr(g, "faces") and len(g.faces)]
    if not geoms:
        raise ValueError("в файле нет треугольников")
    Ps = [np.asarray(g.vertices, np.float32)[np.asarray(g.faces)] for g in geoms]
    return _finalize(np.concatenate(Ps), None)


def load_model(path):
    """Читает файл модели -> Mesh. Бросает ValueError с понятным текстом, если не получилось."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".glb", ".gltf"):
            return _load_gltf(path)
        if ext == ".obj":
            return _load_obj(path)
        if ext == ".fbx":
            return _load_fbx(path)
        if ext == ".stl":
            return _load_stl(path)
        if ext == ".ply":
            return _load_ply(path)
        if ext == ".off":
            return _load_off(path)
        return _load_trimesh(path)
    except ValueError:
        raise
    except MemoryError:
        raise ValueError("не хватило памяти — модель слишком тяжёлая")
    except Exception as e:  # noqa: BLE001
        raise ValueError("не удалось прочитать файл (%s)" % (str(e) or type(e).__name__))


# ----------------------------------------------------------------------------
# Рендер
# ----------------------------------------------------------------------------
CAM_DEFAULT = (0.55, 0.28, 1.0, 0.0, 0.0)      # yaw, pitch, zoom, pan_x, pan_y


def _rot(yaw, pitch):
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], np.float32)
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], np.float32)
    return rx @ ry


def _tex_sample(textures, tid, uv):
    arr = textures[tid][0]
    h, w = arr.shape[:2]
    u = uv[:, 0] - np.floor(uv[:, 0])
    v = uv[:, 1] - np.floor(uv[:, 1])
    x = np.minimum((u * w).astype(np.int64), w - 1)
    y = np.minimum((v * h).astype(np.int64), h - 1)
    return arr[y, x]


def render(mesh, cam, W, H, ss=1, max_tris=None):
    """Рисует модель. cam = (yaw, pitch, zoom, pan_x, pan_y). Возвращает массив (H, W, 4) uint8,
    цвета с предумноженной прозрачностью (фон прозрачный)."""
    yaw, pitch, zoom, pan_x, pan_y = cam
    Wr, Hr = max(1, int(W * ss)), max(1, int(H * ss))
    R = _rot(yaw, pitch)
    P3 = mesh.P
    sel = None
    if max_tris and len(P3) > max_tris:
        step = int(math.ceil(len(P3) / float(max_tris)))
        sel = np.arange(0, len(P3), step)
        P3 = P3[sel]
    M = len(P3)
    D = 3.0
    pts = P3.reshape(-1, 3) @ R.T
    wv = D - pts[:, 2]
    s = 0.5 * min(Wr, Hr) * 0.86 * zoom
    k = s * D / wv
    X = (Wr / 2.0 + pan_x * Wr + pts[:, 0] * k).reshape(M, 3)
    Y = (Hr / 2.0 + pan_y * Hr - pts[:, 1] * k).reshape(M, 3)
    wv = wv.reshape(M, 3)
    zb = np.full(Hr * Wr, np.inf, np.float32)
    tid = np.full(Hr * Wr, -1, np.int32)
    wb = np.zeros((Hr * Wr, 2), np.float32)

    minx, maxx = X.min(axis=1), X.max(axis=1)
    miny, maxy = Y.min(axis=1), Y.max(axis=1)
    den = (X[:, 1] - X[:, 0]) * (Y[:, 2] - Y[:, 0]) - (Y[:, 1] - Y[:, 0]) * (X[:, 2] - X[:, 0])
    ok = (maxx >= 0) & (minx < Wr) & (maxy >= 0) & (miny < Hr) & (wv.min(axis=1) > 0.3) & (np.abs(den) > 1e-9)
    ids = np.nonzero(ok)[0]
    if len(ids):
        x0 = np.maximum(np.floor(minx[ids]), 0).astype(np.int64)
        y0 = np.maximum(np.floor(miny[ids]), 0).astype(np.int64)
        x1 = np.minimum(np.ceil(maxx[ids]), Wr - 1).astype(np.int64)
        y1 = np.minimum(np.ceil(maxy[ids]), Hr - 1).astype(np.int64)
        size = np.maximum(x1 - x0 + 1, y1 - y0 + 1)
        cls = np.ceil(np.log2(np.maximum(size, 1))).astype(np.int64)
        for c in np.unique(cls):
            Kc = 1 << int(c)
            g = np.nonzero(cls == c)[0]
            per = max(1, 1500000 // (Kc * Kc))
            gx = (np.arange(Kc * Kc) % Kc).astype(np.int64)
            gy = (np.arange(Kc * Kc) // Kc).astype(np.int64)
            for a in range(0, len(g), per):
                gi = g[a:a + per]
                tri = ids[gi]
                xa, ya = X[tri], Y[tri]
                px = x0[gi][:, None] + gx[None, :]
                py = y0[gi][:, None] + gy[None, :]
                fx = px + 0.5 - xa[:, 0:1]
                fy = py + 0.5 - ya[:, 0:1]
                v1x, v1y = (xa[:, 1] - xa[:, 0])[:, None], (ya[:, 1] - ya[:, 0])[:, None]
                v2x, v2y = (xa[:, 2] - xa[:, 0])[:, None], (ya[:, 2] - ya[:, 0])[:, None]
                dn = (v1x * v2y - v1y * v2x)
                b1 = (fx * v2y - fy * v2x) / dn
                b2 = (v1x * fy - v1y * fx) / dn
                b0 = 1.0 - b1 - b2
                eps = -1e-4
                inside = (b0 >= eps) & (b1 >= eps) & (b2 >= eps) & (px < Wr) & (py < Hr)
                ti, si = np.nonzero(inside)
                if len(ti) == 0:
                    continue
                iw = 1.0 / wv[tri]
                q0 = b0[ti, si] * iw[ti, 0]
                q1 = b1[ti, si] * iw[ti, 1]
                q2 = b2[ti, si] * iw[ti, 2]
                S = q0 + q1 + q2
                depth = (1.0 / S).astype(np.float32)
                pix = py[ti, si] * Wr + px[ti, si]
                keep = depth < zb[pix]
                if not keep.any():
                    continue
                ti, pix, depth = ti[keep], pix[keep], depth[keep]
                w0 = (q0[keep] / S[keep]).astype(np.float32)
                w1 = (q1[keep] / S[keep]).astype(np.float32)
                o = np.lexsort((depth, pix))
                ps = pix[o]
                first = np.empty(len(ps), bool)
                first[0] = True
                first[1:] = ps[1:] != ps[:-1]
                o = o[first]
                pp = pix[o]
                zb[pp] = depth[o]
                tid[pp] = tri[ti[o]]
                wb[pp, 0] = w0[o]
                wb[pp, 1] = w1[o]

    out = np.zeros((Hr, Wr, 4), np.float32)
    vis = np.nonzero(tid >= 0)[0]
    if len(vis):
        t = tid[vis]
        w0 = wb[vis, 0][:, None]
        w1 = wb[vis, 1][:, None]
        w2 = 1.0 - w0 - w1
        src = sel[t] if sel is not None else t           # номера в исходной модели
        Nn = mesh.N[src]
        n = Nn[:, 0] * w0 + Nn[:, 1] * w1 + Nn[:, 2] * w2
        n = n @ R.T
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]
        n = np.where((n[:, 2] < 0)[:, None], -n, n)
        alb = mesh.base[src].copy()
        if mesh.C is not None:
            Cc = mesh.C[src]
            alb *= Cc[:, 0] * w0 + Cc[:, 1] * w1 + Cc[:, 2] * w2
        alive = np.ones(len(vis), bool)
        if mesh.UV is not None and mesh.textures:
            tt = mesh.tex[src]
            Uv = mesh.UV[src]
            uv = Uv[:, 0] * w0 + Uv[:, 1] * w1 + Uv[:, 2] * w2
            for ti_ in np.unique(tt):
                if ti_ < 0 or ti_ >= len(mesh.textures):
                    continue
                m = tt == ti_
                smp = _tex_sample(mesh.textures, int(ti_), uv[m]).astype(np.float32) / 255.0
                alb[m] *= smp[:, :3]
                if mesh.textures[int(ti_)][1]:
                    alive[np.nonzero(m)[0][smp[:, 3] < 0.5]] = False
        l1 = np.array([-0.40, 0.55, 0.75], np.float32)
        l1 /= np.linalg.norm(l1)
        l2 = np.array([0.80, -0.30, 0.35], np.float32)
        l2 /= np.linalg.norm(l2)
        d1 = np.clip(n @ l1, 0, 1)
        d2 = np.clip(n @ l2, 0, 1)
        amb = 0.24 + 0.12 * (n[:, 1] * 0.5 + 0.5)
        col = alb * (amb + 0.70 * d1 + 0.20 * d2)[:, None]
        hv = l1 + np.array([0, 0, 1], np.float32)
        hv /= np.linalg.norm(hv)
        col += (np.clip(n @ hv, 0, 1) ** 36 * 0.16)[:, None]
        col += ((1.0 - np.clip(n[:, 2], 0, 1)) ** 3 * 0.10)[:, None] * np.array([0.45, 0.65, 1.0], np.float32)
        np.clip(col, 0, 1, out=col)
        flat = out.reshape(-1, 4)
        flat[vis[alive], :3] = col[alive]
        flat[vis[alive], 3] = 1.0
    if ss > 1:
        out = out[:Hr // ss * ss, :Wr // ss * ss]
        out = out.reshape(Hr // ss, ss, Wr // ss, ss, 4)
        a = out[..., 3:4]
        prem = (out[..., :3] * a).mean(axis=(1, 3))
        al = a.mean(axis=(1, 3))
        out = np.concatenate([prem, al], axis=2)
    else:
        out[..., :3] *= out[..., 3:4]
    return (out * 255.0 + 0.5).astype(np.uint8)


def render_thumb(mesh, size=192):
    return render(mesh, CAM_DEFAULT, size, size, ss=2, max_tris=250000)
