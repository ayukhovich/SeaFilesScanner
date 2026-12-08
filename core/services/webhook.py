"""Обработка Seafile webhook: скачивание, конвертация, версии и события."""
import logging
import os
from datetime import datetime

from core import repo
from core.db import get_file_created_at
from core.services.conversion import convert_to_pdf
from core.services.seafile import download_file
from settings import settings

logger = logging.getLogger(__name__)


def process_webhook_data(data) -> dict:
    """Обрабатывает один webhook или список событий и возвращает сводку."""
    events = data if isinstance(data, list) else [data]
    summary = {"events": 0, "processed": 0, "deleted": 0, "failed": 0}

    for event in events:
        if not isinstance(event, dict):
            continue
        summary["events"] += 1

        repo_id = event.get("repo_id")
        path = event.get("path", "")
        op = event.get("op") or event.get("operation")
        commit_id = event.get("commit_id")
        if not path or not repo_id:
            continue

        ext = os.path.splitext(path)[1].lower()
        file_name = os.path.basename(path)
        # Игнорируем форматы, которые не разрешены в config.yaml.
        if ext not in settings.allowed_extensions:
            continue

        if op in ("add", "edit"):
            # Скачиваем в downloads с timestamp, чтобы не перезаписать
            # предыдущую версию до записи новой в БД.
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            local_path = settings.download_dir / f"{ts}_{file_name}"

            if not download_file(repo_id, path, local_path, commit_id):
                summary["failed"] += 1
                continue

            # Office-файлы конвертируем в PDF; если конвертация не удалась,
            # сохраняем исходник как обработанный файл.
            final_path = local_path
            if ext in settings.convert_extensions:
                pdf_path = (
                    settings.download_dir
                    / f"{ts}_{os.path.splitext(file_name)[0]}.pdf"
                )
                if convert_to_pdf(local_path, pdf_path):
                    final_path = pdf_path

            # Исходники версионируются отдельно от PDF: v1, v2, ...
            source_file_id = None
            if ext in settings.source_extensions:
                version_num = repo.next_version_num(repo_id, path)
                source_file_id = repo.add_source_file(
                    original_name=file_name,
                    file_ext=ext,
                    path_in_seafile=path,
                    repo_id=repo_id,
                    commit_id=commit_id or "",
                    version_num=version_num,
                    local_path=local_path,
                    file_size=os.path.getsize(local_path),
                    file_created_at=get_file_created_at(local_path),
                )

            repo.add_processed_file(
                file_name=final_path.name,
                original_name=file_name,
                path_in_seafile=path,
                local_path=final_path,
                repo_id=repo_id,
                action=op,
                file_created_at=get_file_created_at(final_path),
                source_file_id=source_file_id,
            )
            summary["processed"] += 1

        elif op == "delete":
            # Удаление только фиксируем; локальные копии оставляем для истории.
            repo.add_deleted_file(file_name, path)
            summary["deleted"] += 1

    return summary
