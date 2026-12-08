"""Журналирование изменений рабочих настроек и шаблонов писем."""
import logging

from core import repo

logger = logging.getLogger(__name__)


def log_changes(
    scope: str,
    old: dict,
    new: dict,
    keys=None,
    source: str | None = None,
) -> None:
    """Пишет в БД только реально изменившиеся ключи (старое -> новое)."""
    checked = list(keys) if keys is not None else [
        key for key in new if key in old
    ]
    changes = {}
    for key in checked:
        before, after = old.get(key), new.get(key)
        if str(before) != str(after):
            changes[str(key)] = {"old": before, "new": after}
    if not changes:
        return
    try:
        repo.add_settings_change(scope, changes, source)
    except Exception as exc:
        logger.warning("Could not write settings change log: %s", exc)
