"""
Конвертация документов в PDF.
Стратегия:
  1. Для Word — docx2pdf (быстрее).
  2. Для Word и Excel/PPT — LibreOffice CLI (универсально).
LibreOffice берётся из settings.libreoffice_bin.
"""
import logging
import subprocess
import sys
from pathlib import Path

from settings import settings

logger = logging.getLogger(__name__)

# docx2pdf работает только с Word
DOCX2PDF_EXTS = {".docx", ".doc"}

# LibreOffice умеет всё перечисленное
LIBREOFFICE_EXTS = {
    ".docx", ".doc", ".xlsx", ".xls",
    ".pptx", ".ppt", ".odt", ".ods", ".odp",
}


def convert_to_pdf(input_path: Path, output_path: Path) -> bool:
    """
    Конвертирует Word/Excel/PPT в PDF.
    Возвращает True при успехе.
    """
    input_path = Path(input_path).resolve()
    output_path = Path(output_path).resolve()

    ext = input_path.suffix.lower()
    if ext not in LIBREOFFICE_EXTS:
        logger.warning(f"Формат {ext} не поддерживается: {input_path.name}")
        return False

    if not input_path.exists():
        logger.error(f"Исходный файл не найден: {input_path}")
        return False

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # 1) docx2pdf — только для Word и только на Windows/macOS
    if ext in DOCX2PDF_EXTS and sys.platform in ("win32", "darwin"):
        try:
            from docx2pdf import convert
            convert(str(input_path), str(output_path))
            if output_path.exists() and output_path.stat().st_size > 0:
                logger.debug(f"docx2pdf OK: {input_path.name} → {output_path.name}")
                return True
        except Exception as e:
            logger.warning(f"docx2pdf failed ({input_path.name}): {e}")

    # 2) LibreOffice CLI
    try:
        cmd = [
            settings.libreoffice_bin,
            "--headless",
            "--norestore",
            "--convert-to", "pdf",
            "--outdir", str(output_path.parent),
            str(input_path),
        ]
        logger.debug(f"LibreOffice cmd: {' '.join(cmd)}")

        result = subprocess.run(
            cmd,
            check=False,  # сами проверим код возврата
            timeout=settings.convert_timeout_sec,
            capture_output=True,
        )

        if result.returncode != 0:
            stderr = result.stderr.decode(errors="ignore")[:500]
            logger.error(
                f"LibreOffice вернул код {result.returncode} "
                f"для {input_path.name}. stderr: {stderr}"
            )
            return False

        generated = output_path.parent / f"{input_path.stem}.pdf"
        if generated.exists() and generated.stat().st_size > 0:
            if generated != output_path:
                # если outdir содержит файл с тем же именем, что и целевой
                generated.replace(output_path)
            logger.debug(f"LibreOffice OK: {input_path.name} → {output_path.name}")
            return True

        logger.error(
            f"LibreOffice не создал PDF для {input_path.name}. "
            f"stdout: {result.stdout.decode(errors='ignore')[:300]}"
        )
        return False

    except FileNotFoundError:
        logger.error(
            f"❌ LibreOffice не найден по пути: {settings.libreoffice_bin}\n"
            f"   Укажите правильный путь в .env: LIBREOFFICE_BIN=..."
        )
        return False
    except subprocess.TimeoutExpired:
        logger.error(
            f"LibreOffice timeout ({settings.convert_timeout_sec}s) "
            f"для {input_path.name}"
        )
        return False
    except Exception as e:
        logger.exception(f"LibreOffice failed для {input_path.name}: {e}")
        return False