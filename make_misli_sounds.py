# Architectus — генератор звуков «бормотание» для папки misli
# Copyright (C) 2026 erublazepro
# SPDX-License-Identifier: GPL-3.0-or-later
"""Синтезирует три коротких звука (хм-м, бормотание, мм-хм) кодом, без записей и чужих файлов.
Запуск: python make_misli_sounds.py  -> файлы появятся в папке misli рядом со скриптом. Нужен numpy.
"""
import os
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "misli")
os.makedirs(OUT, exist_ok=True)
import numpy as np, wave
SR = 44100
rng = np.random.default_rng(7)

def kf(points, n, dur):
    """ключевые точки [(t, v), ...] -> массив значений на каждый отсчёт (плавно)"""
    t = np.linspace(0, dur, n, endpoint=False)
    ts, vs = zip(*points)
    y = np.interp(t, ts, vs)
    k = int(SR * 0.012)                       # лёгкое сглаживание
    return np.convolve(np.pad(y, (k, k), mode="edge"), np.ones(2*k+1)/(2*k+1), mode="valid")[:n]

def smooth_noise(n, hz):
    m = int(n / (SR / hz)) + 3
    pts = rng.standard_normal(m)
    return np.interp(np.linspace(0, m-1, n), np.arange(m), pts)

def voice(dur, f0pts, amp, formants, nasal, breath=0.0):
    """formants: список из (ключевые точки частоты, ширина, усиление); nasal: ключевые точки 0..1"""
    n = int(SR * dur)
    f0 = kf(f0pts, n, dur) * (1 + 0.006 * smooth_noise(n, 9))       # лёгкая дрожь голоса
    phase = 2*np.pi*np.cumsum(f0)/SR
    A = kf(amp, n, dur)
    nas = kf(nasal, n, dur)
    F = [(kf(p, n, dur), bw, g) for p, bw, g in formants]
    out = np.zeros(n)
    kmax = int(6000 / f0.min())
    for k in range(1, kmax+1):
        fh = k * f0
        env = np.zeros(n)
        for Fi, bw, g in F:
            env += g / (1 + ((fh - Fi) / bw) ** 2)
        env *= 1 - 0.85 * nas / (1 + ((fh - 950) / 220) ** 2)       # носовой «провал»
        env *= 1 / (k ** 1.1)                                       # спад спектра голоса
        env *= (fh < 5800)
        out += env * np.sin(k*phase + k*0.3)
    out *= A
    if breath:
        nz = rng.standard_normal(n)
        b = np.convolve(nz, np.ones(6)/6, mode="same") - np.convolve(nz, np.ones(40)/40, mode="same")
        out += breath * b * A
    return out

def noise_burst(n, start, dur, level, lo=1500):
    """короткий шумовой всплеск (согласный)"""
    out = np.zeros(n); m = int(SR*dur); s = max(0, int(SR*start))
    nz = rng.standard_normal(m)
    nz = nz - np.convolve(nz, np.ones(int(SR/lo*3))/int(SR/lo*3), mode="same")
    out[s:s+m] = nz * np.hanning(m) * level
    return out

def finish(x, name, peak=0.72):
    n = len(x); f = int(SR*0.02)
    x[:f] *= np.linspace(0, 1, f); x[-f:] *= np.linspace(1, 0, f)
    x = x - x.mean()
    x = x / np.max(np.abs(x)) * peak
    pcm = (x * 32767).astype("<i2")
    with wave.open(name, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
    return x

# ---- 1. «Хм-м?» — задумчивое: пауза-вдох, затем низкое «м-м», голос поднимается вопросом
d = 1.5
vowel_hm = [([(0,500),(0.4,520),(d,480)],110,1.0), ([(0,1400),(0.4,1450),(d,1300)],140,0.5), ([(0,2500),(d,2450)],200,0.25)]
nasal_hm = [(0,0.9),(0.55,0.9),(0.7,0.3),(0.95,0.2),(1.2,0.8),(d,0.9)]
x = voice(d, [(0,118),(0.25,126),(0.55,108),(0.8,104),(1.1,124),(1.3,142),(d,128)],
          [(0,0),(0.06,0.5),(0.25,0.9),(0.6,0.85),(0.7,0.5),(0.9,0.55),(1.2,0.8),(1.4,0.4),(d,0)],
          [(a,b,c) for a,b,c in [([(0,260),(0.6,300),(0.8,520),(1.1,330),(d,280)],90,1.0),
                                  ([(0,1050),(0.6,1100),(0.8,1500),(1.1,1150),(d,1100)],130,0.35),
                                  ([(0,2400),(d,2450)],200,0.2)]],
          nasal_hm, breath=0.01)
x += noise_burst(len(x), 0.0, 0.18, 0.05, lo=2000)            # лёгкий вдох перед «хм»
finish(x, os.path.join(OUT, "murmur_hm.wav"))

# ---- 2. Бормотание под нос: «бу-ру-ма-бу-ра…» — быстрые слоги без слов
d = 1.9
sy = [0.0, 0.34, 0.68, 1.02, 1.36]          # начало слогов
vowels = [(420,900,2300),(560,1300,2500),(700,1250,2400),(400,850,2300),(620,1350,2500)]
f1=[];f2=[];f3=[];amp=[(0,0)]
for t0,(a,b,c) in zip(sy,vowels):
    f1+=[(t0,a)];f2+=[(t0,b)];f3+=[(t0,c)]
    amp+=[(t0+0.02,0.1),(t0+0.07,0.85),(t0+0.2,0.7),(t0+0.29,0.12)]
f1+=[(d,vowels[-1][0])];f2+=[(d,vowels[-1][1])];f3+=[(d,vowels[-1][2])]
amp+=[(1.82,0.0),(d,0)]
f0=[(0,100),(0.2,106),(0.34,98),(0.55,108),(0.68,96),(0.9,104),(1.02,94),(1.25,102),(1.36,92),(1.7,86),(d,82)]
x = voice(d, f0, amp, [(f1,100,1.0),(f2,130,0.55),(f3,200,0.25)], [(0,0.0),(d,0.0)], breath=0.02)
for t0 in sy:                                                # согласные «б/р/м» между слогами
    x += noise_burst(len(x), t0-0.005, 0.03, 0.10, lo=900)
finish(x, os.path.join(OUT, "murmur_mumble.wav"))

# ---- 3. «Мм-хм» — низкое «угу» сам с собой: две ноты, вторая выше, между ними вдох
d = 1.15
nasal = [(0,0.9),(0.38,0.9),(0.5,0.4),(0.62,0.2),(0.72,0.85),(0.95,0.9),(d,0.9)]
f1=[(0,280),(0.4,300),(0.62,480),(0.75,300),(d,280)]
f2=[(0,1050),(0.4,1080),(0.62,1350),(0.75,1100),(d,1050)]
x = voice(d, [(0,100),(0.2,102),(0.4,100),(0.62,112),(0.75,128),(0.95,122),(d,108)],
          [(0,0),(0.04,0.8),(0.3,0.9),(0.42,0.6),(0.52,0.12),(0.6,0.3),(0.72,0.95),(0.95,0.7),(d,0)],
          [(f1,95,1.0),(f2,130,0.35),([(0,2450),(d,2450)],200,0.18)], nasal, breath=0.012)
x += noise_burst(len(x), 0.45, 0.14, 0.07, lo=2500)         # «х» посередине
finish(x, os.path.join(OUT, "murmur_mm_hm.wav"))
