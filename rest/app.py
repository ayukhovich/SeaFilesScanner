"""Фабрика Flask-приложения REST core."""
import logging

from flask import Flask, jsonify
from flask_swagger_ui import get_swaggerui_blueprint

from core.db import init_db, recover_interrupted_scan_runs
from rest.openapi import build_openapi_spec
from rest.routes import BLUEPRINTS
from settings import settings

logger = logging.getLogger(__name__)


def create_app() -> Flask:
    """Создаёт REST-приложение, схему БД и регистрирует все blueprints."""
    init_db()
    # После перезагрузки системы в БД могли остаться running-запуски от
    # прошлого процесса. Закрываем их, иначе они блокируют расписание.
    recover_interrupted_scan_runs()
    app = Flask(__name__)
    # JSON без ASCII-экранирования удобнее для русских отчётов и UI.
    app.config["JSON_AS_ASCII"] = False
    # Тот же лимит ограничивает multipart-загрузки scan worker-а.
    app.config["MAX_CONTENT_LENGTH"] = max(1, settings.scan_max_upload_mb) * 1024 * 1024

    for blueprint in BLUEPRINTS:
        app.register_blueprint(blueprint)

    @app.get("/openapi.json")
    def openapi_spec():
        """Публичная OpenAPI-спецификация для Swagger UI и клиентов."""
        return jsonify(build_openapi_spec())

    # /docs и /openapi.json намеренно доступны без токена.
    app.register_blueprint(
        get_swaggerui_blueprint(
            "/docs",
            "/openapi.json",
            config={
                "app_name": "Seafiles Bot REST API",
                "validatorUrl": None,
                "persistAuthorization": True,
            },
        )
    )

    @app.get("/")
    def index():
        """Корневой ответ со ссылками на API и документацию."""
        return jsonify(
            {
                "service": "seafiles-bot-rest",
                "status": "ok",
                "api": "/api",
                "docs": "/docs",
                "openapi": "/openapi.json",
            }
        )

    @app.errorhandler(404)
    def not_found(_error):
        """Единый JSON-формат для неизвестного маршрута."""
        return jsonify({"error": "not found"}), 404

    @app.errorhandler(405)
    def method_not_allowed(_error):
        """Единый JSON-формат для неподдерживаемого метода."""
        return jsonify({"error": "method not allowed"}), 405

    @app.errorhandler(413)
    def too_large(_error):
        """Единый JSON-ответ при превышении scan.max_upload_mb."""
        return jsonify({"error": "payload too large"}), 413

    @app.errorhandler(Exception)
    def internal_error(error):
        """Логирует необработанное исключение и отдаёт 500 JSON."""
        logger.exception("Unhandled REST error")
        return jsonify({"error": str(error)}), 500

    logger.info(
        "REST core ready on %s:%s",
        settings.rest_api_host,
        settings.rest_api_port,
    )
    return app
