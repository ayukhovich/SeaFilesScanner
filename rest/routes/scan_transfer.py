"""REST-эндпоинты для удалённых scan/import worker-ов."""
from flask import Blueprint, jsonify, request

from core.services import scan_transfer
from rest.auth import require_auth

bp = Blueprint("scan_transfer", __name__, url_prefix="/api/scan")


def _json_body() -> dict:
    """Возвращает JSON-объект или выбрасывает ValueError для 400-ответа."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValueError("invalid JSON")
    return payload


@bp.post("/runs")
@require_auth
def start_run():
    """Создаёт scan-run; worker получает id для последующих submit/finish."""
    try:
        payload = _json_body()
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    source = str(payload.get("source") or "remote")[:50]
    try:
        total = max(0, int(payload.get("total") or 0))
    except (TypeError, ValueError):
        total = 0
    run_id = scan_transfer.start_scan(source, total=total)
    return jsonify({"run_id": run_id, "source": source}), 201


@bp.post("/runs/<int:run_id>/heartbeat")
@require_auth
def heartbeat_run(run_id: int):
    """Продлевает активный запуск, пока worker обрабатывает файлы."""
    try:
        scan_transfer.heartbeat_scan(run_id)
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify({"ok": True, "run_id": run_id})


@bp.post("/runs/<int:run_id>/finish")
@require_auth
def finish_run(run_id: int):
    """Закрывает scan-run и сохраняет итоговую статистику/ошибку."""
    try:
        payload = _json_body()
        scan_transfer.finish_scan(
            run_id,
            payload.get("stats") or {},
            error=payload.get("error"),
        )
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"ok": True, "run_id": run_id})


@bp.post("/check")
@require_auth
def check_file():
    """Проверяет хэш файла и сообщает worker-у, нужна ли конвертация."""
    try:
        payload = _json_body()
        result = scan_transfer.check_file(
            original_name=str(payload.get("original_name") or ""),
            relative_path=str(payload.get("relative_path") or ""),
            sha256=str(payload.get("sha256") or ""),
        )
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@bp.post("/submit")
@require_auth
def submit_file():
    """Принимает multipart с PDF/исходником и результатом обработки файла."""
    form = request.form
    try:
        run_id = int(form.get("run_id") or 0)
        source_size = int(form.get("source_size") or 0)
        duration_ms = int(form.get("duration_ms") or 0)
    except ValueError:
        return jsonify({"error": "run_id, source_size and duration_ms must be integers"}), 400

    # Вложения читаются только из multipart-полей pdf/source; текстовые
    # параметры приходят в form и валидируются сервисом.
    try:
        result = scan_transfer.submit_file(
            run_id=run_id,
            original_name=form.get("original_name", ""),
            relative_path=form.get("relative_path", ""),
            sha256=form.get("sha256", ""),
            crc32=form.get("crc32", ""),
            source_size=source_size,
            status=form.get("status", ""),
            duration_ms=duration_ms,
            error=form.get("error") or None,
            file_created_at=form.get("file_created_at") or None,
            pdf=request.files.get("pdf"),
            source=request.files.get("source"),
        )
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result), 201
