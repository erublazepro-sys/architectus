# Architectus — подготовка моделей офлайн-переводчика
# Copyright (C) 2026 erublazepro
# SPDX-License-Identifier: GPL-3.0-or-later
"""Запускается ОДИН раз разработчиком (нужен интернет, примерно 3 ГБ свободного места).

    python -m venv venv_models
    venv_models\\Scripts\\activate
    pip install -r requirements-setup.txt
    python setup_translator.py                 (Whisper small)
    python setup_translator.py --whisper base  (быстрее, но хуже распознаёт)

Результат — папка models рядом с этим файлом. torch и transformers нужны только здесь,
в сборку программы они не входят.
"""
import argparse
import os
import sys

from translator_offline import PAIRS, missing_models, pair_name

BASE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--whisper", default="small", choices=("base", "small", "medium"))
    ap.add_argument("--force", action="store_true", help="скачать и сконвертировать заново")
    args = ap.parse_args()
    out = os.path.join(BASE, "models")
    os.makedirs(out, exist_ok=True)

    from ctranslate2.converters import TransformersConverter
    from faster_whisper import download_model

    whisper_dir = os.path.join(out, "whisper")
    if args.force or not os.path.isfile(os.path.join(whisper_dir, "model.bin")):
        print(f"Whisper {args.whisper}...")
        download_model(args.whisper, output_dir=whisper_dir)

    failed = []
    for src, dst in PAIRS:
        name = pair_name(src, dst)
        target = os.path.join(out, name)
        if not args.force and name not in missing_models(out, src, dst):
            print(f"{name}: уже есть")
            continue
        print(f"{name}: скачиваю и конвертирую...")
        try:
            TransformersConverter(f"Helsinki-NLP/{name}",
                                  copy_files=["source.spm", "target.spm"]
                                  ).convert(target, quantization="int8", force=True)
        except Exception as exc:  # noqa: BLE001
            print(f"  ОШИБКА: {exc}")
            failed.append(name)

    if failed:
        print("Не получилось:", ", ".join(failed))
        return 1
    check()
    return 0


def check():
    """Пробный перевод всеми шестью моделями — посмотри глазами, что текст осмысленный."""
    from translator_offline import OfflineTranslator
    samples = {"ru": "Привет! Как у тебя дела сегодня?", "en": "Hello! How are you today?",
               "uk": "Привіт! Як у тебе справи сьогодні?"}
    engine = OfflineTranslator(os.path.join(BASE, "models"))
    engine.load_speech()
    for src, dst in PAIRS:
        print(f"{src} -> {dst}: {engine.translate(samples[src], src, dst)}")
    print("Готово.")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
