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

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Отключаем сеть
os.environ.setdefault("SEAFILE_URL", "http://localhost:1")
os.environ.setdefault("SEAFILE_USERNAME", "test")
os.environ.setdefault("SEAFILE_PASSWORD", "test")
os.environ.setdefault("BOT_TOKEN", "TEST_MODE_DISABLED")
os.environ.setdefault("EMAIL_ENABLED", "false")

from settings import settings          # noqa: E402
from core.services.importer import (   # noqa: E402
    run_test_conversion,
    get_test_stats,
)


def main() -> int:
    """Разбирает аргументы CLI и выполняет выбранный режим."""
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
        print("Resetting...")
        for f in (settings.db_path,
                  Path(str(settings.db_path) + "-wal"),
                  Path(str(settings.db_path) + "-shm")):
            if f.exists():
                f.unlink()
                print(f"  removed: {f}")
        if settings.download_dir.exists():
            for f in settings.download_dir.glob("*"):
                if f.is_file():
                    f.unlink()
            print(f"  cleared: {settings.download_dir}")
        print("Done\n")

    # ---- check ----
    if args.check:
        settings.debug_print()
        if not settings.libreoffice_available():
            print("\nLibreOffice NOT FOUND")
            print(f"   Path from .env: {settings.libreoffice_bin}")
            return 1
        print("\nLibreOffice available")
        print(f"INPUT_FOLDER: {settings.input_folder.resolve()}")
        print(f"DOWNLOAD_DIR: {settings.download_dir.resolve()}")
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
                       headers=["ID", "File", "Status", "PDF", "SHA-256", "Date"],
                       tablefmt="grid"))
        return 0

    # ---- основная работа ----
    stats = run_test_conversion()
    return 0 if stats["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())