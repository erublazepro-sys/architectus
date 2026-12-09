# Architectus — офлайн-переводчик речи
# Copyright (C) 2026 erublazepro
# SPDX-License-Identifier: GPL-3.0-or-later
"""Распознавание речи (Whisper через faster-whisper) и перевод (OPUS-MT через CTranslate2).

Всё работает на компьютере пользователя: в интернет не уходит ни звук, ни текст.
Модели готовит setup_translator.py, они лежат в папке models:
    models/whisper/           — распознавание речи
    models/opus-mt-ru-en/ ... — по папке на каждое направление перевода
Модуль не зависит от Qt. Тяжёлые библиотеки импортируются только при первом использовании.
"""
import json
import os
import re
import threading

LANGS = ("ru", "en", "uk")
PAIRS = tuple((a, b) for a in LANGS for b in LANGS if a != b)
LIBRARIES = (("faster_whisper", "faster-whisper"), ("ctranslate2", "ctranslate2"),
             ("sentencepiece", "sentencepiece"), ("numpy", "numpy"))
WHISPER_RATE = 16000
_LANG_TOKENS = {"ru": (">>rus<<", ">>ru<<"), "en": (">>eng<<", ">>en<<"), "uk": (">>ukr<<", ">>uk<<")}


def pair_name(src, dst):
    return f"opus-mt-{src}-{dst}"


def missing_libraries():
    """Имена пакетов для pip, которые не получилось импортировать."""
    missing = []
    for module, package in LIBRARIES:
        try:
            __import__(module)
        except (ImportError, OSError):   # OSError — не загрузилась DLL
            missing.append(package)
    return missing


def missing_models(models_dir, src, dst):
    """Каких папок с моделями не хватает для направления src -> dst."""
    need = [("whisper", ("model.bin", "config.json"))]
    if src != dst:
        need.append((pair_name(src, dst), ("model.bin", "source.spm", "target.spm")))
    return [name for name, files in need
            if not all(os.path.isfile(os.path.join(models_dir, name, f)) for f in files)]


def split_sentences(text, limit=400):
    """OPUS-MT переводит по одному предложению; слишком длинные куски режем по словам."""
    out = []
    for part in re.split(r"(?<=[.!?…])\s+", text.strip()):
        while len(part) > limit:
            cut = part.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out


def pcm_to_float16k(data, rate):
    """16-битный моно PCM любой частоты -> float32 16 кГц (формат Whisper)."""
    import numpy as np
    audio = np.frombuffer(data[:len(data) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    if rate == WHISPER_RATE or not audio.size:
        return audio
    if rate > WHISPER_RATE:
        # простое сглаживание перед понижением частоты, чтобы не было наложения спектров
        width = int(round(rate / WHISPER_RATE))
        if width > 1:
            audio = np.convolve(audio, np.ones(width, dtype=np.float32) / width, mode="same")
    size = int(round(audio.size * WHISPER_RATE / float(rate)))
    return np.interp(np.arange(size) * (rate / float(WHISPER_RATE)),
                     np.arange(audio.size), audio).astype(np.float32)


class OfflineTranslator:
    """Лениво загружает модели и держит их в памяти."""

    def __init__(self, models_dir):
        self.models_dir = models_dir
        self._lock = threading.Lock()
        self._whisper = None
        self._pairs = {}

    # ---- загрузка
    def load_speech(self):
        with self._lock:
            if self._whisper is None:
                from faster_whisper import WhisperModel
                self._whisper = WhisperModel(os.path.join(self.models_dir, "whisper"),
                                             device="cpu", compute_type="int8",
                                             local_files_only=True)
            return self._whisper

    def load_pair(self, src, dst):
        with self._lock:
            if (src, dst) not in self._pairs:
                import ctranslate2
                import sentencepiece as spm
                path = os.path.join(self.models_dir, pair_name(src, dst))
                model = ctranslate2.Translator(path, device="cpu", compute_type="int8")
                # модели читаем через байты: sentencepiece в Windows не открывает пути с кириллицей
                processors = []
                for name in ("source.spm", "target.spm"):
                    with open(os.path.join(path, name), "rb") as f:
                        processors.append(spm.SentencePieceProcessor(model_proto=f.read()))
                self._pairs[(src, dst)] = (model, processors[0], processors[1],
                                           self._target_token(path, dst))
            return self._pairs[(src, dst)]

    @staticmethod
    def _target_token(path, dst):
        """Многоязычным моделям нужен токен языка перевода (>>ukr<<). Берём из словаря модели."""
        for name in ("shared_vocabulary.json", "source_vocabulary.json"):
            try:
                with open(os.path.join(path, name), encoding="utf-8") as f:
                    vocab = set(json.load(f))
            except (OSError, ValueError):
                continue
            for token in _LANG_TOKENS.get(dst, ()):
                if token in vocab:
                    return token
        return None

    # ---- работа
    def recognize(self, data, rate, lang):
        """Фраза (16-бит моно PCM) -> текст. Тишина и шум дают пустую строку."""
        model = self.load_speech()
        segments, _info = model.transcribe(
            pcm_to_float16k(data, rate), language=lang, task="transcribe", beam_size=1,
            vad_filter=True, condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments
                        if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.8)).strip()

    def translate(self, text, src, dst):
        if src == dst or not text.strip():
            return text.strip()
        model, source_sp, target_sp, token = self.load_pair(src, dst)
        batch = []
        for sentence in split_sentences(text):
            pieces = source_sp.encode(sentence, out_type=str)
            batch.append(([token] if token else []) + pieces + ["</s>"])
        if not batch:
            return ""
        results = model.translate_batch(batch, beam_size=4, max_decoding_length=256,
                                        repetition_penalty=1.1)
        return " ".join(
            target_sp.decode([p for p in r.hypotheses[0] if p not in ("</s>", "<pad>")])
            for r in results).strip()
