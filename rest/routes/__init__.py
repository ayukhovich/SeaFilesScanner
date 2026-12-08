"""Набор Flask blueprints, регистрируемых в REST-приложении."""
from rest.routes.actions import bp as actions_bp
from rest.routes.auth import bp as auth_bp
from rest.routes.core import bp as core_bp
from rest.routes.logs import bp as logs_bp
from rest.routes.scan_transfer import bp as scan_transfer_bp
from rest.routes.scans import bp as scans_bp
from rest.routes.settings import bp as settings_bp
from rest.routes.sources import bp as sources_bp

BLUEPRINTS = (
    auth_bp,
    core_bp,
    logs_bp,
    sources_bp,
    scans_bp,
    scan_transfer_bp,
    settings_bp,
    actions_bp,
)
