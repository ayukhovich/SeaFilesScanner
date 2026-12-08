#!/usr/bin/env python3
"""
CLI тестовой конвертации.
Читает INPUT_FOLDER, пишет в DOWNLOAD_DIR.
"""
import argparse
import os
import sys
from pathlib import Path

from tabulate import tabulate

# Отключаем сеть
os.environ.setdefault("SEAFILE_URL", "http://localhost:1")
os.environ.setdefault("SEAFILE_USERNAME", "test")
os.environ.setdefault("SEAFILE_PASSWORD", "test")
os.environ.setdefault("BOT_TOKEN", "TEST_MODE_DISABLED")
os.environ.setdefault("EMAIL_ENABLED", "false")

from settings import settings          # noqa: E402
from test_converter import (           # noqa: E402
    run_test_conversion,
    get_test_stats,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Тестовая конвертация в PDF")
    parser.add_argument("--input", default=None,
                        help="Переопределить INPUT_FOLDER")
    parser.add_argument("--output", default=None,
                        help="Переопределить DOWNLOAD_DIR")
    parser.add_argument("--stats", action="store_true",
                        help="Показать последние результаты")
    parser.add_argument("--reset", action="store_true",
                        help="Удалить БД и все сгенерированные файлы")
    parser.add_argument("--check", action="store_true",
                        help="Проверить настройки и LibreOffice")
    args = parser.parse_args()

    # ---- reset ----
    if args.reset:
        print("🧹 Сброс...")
        for f in (settings.db_path,
                  Path(str(settings.db_path) + "-wal"),
                  Path(str(settings.db_path) + "-shm")):
            if f.exists():
                f.unlink()
                print(f"  удалено: {f}")
        if settings.download_dir.exists():
            for f in settings.download_dir.glob("*"):
                if f.is_file():
                    f.unlink()
            print(f"  очищено: {settings.download_dir}")
        print("✅ Готово\n")

    # ---- check ----
    if args.check:
        settings.debug_print()
        if not settings.libreoffice_available():
            print("\n❌ LibreOffice НЕ НАЙДЕН")
            print(f"   Путь из .env: {settings.libreoffice_bin}")
            return 1
        print("\n✅ LibreOffice доступен")
        print(f"📂 INPUT_FOLDER: {settings.input_folder.resolve()}")
        print(f"📂 DOWNLOAD_DIR: {settings.download_dir.resolve()}")
        return 0

    # ---- переопределения ----
    if args.input:
        settings.input_folder = Path(args.input)
        settings.ensure_dirs()
    if args.output:
        settings.download_dir = Path(args.output)
        settings.ensure_dirs()

    # ---- stats ----
    if args.stats:
        rows = get_test_stats()
        data = [[r["id"], r["source_name"], r["status"],
                 f"{r['pdf_size']} B" if r["pdf_size"] else "-",
                 (r["sha256"] or "-")[:12],
                 r["created_at"][:16]] for r in rows]
        print(tabulate(data,
                       headers=["ID", "Файл", "Статус", "PDF", "SHA-256", "Дата"],
                       tablefmt="grid"))
        return 0

    # ---- основная работа ----
    stats = run_test_conversion()
    return 0 if stats["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())