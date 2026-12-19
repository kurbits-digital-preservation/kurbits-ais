import platform
from importlib.metadata import version as package_version, PackageNotFoundError

import sqlalchemy as sa
from flask import current_app
from flask_login import login_required, current_user

from app.api.v1 import bp
from app.api.v1.helpers import success, error
from app.extensions import db
from app.version import version_info


def _db_revision() -> str | None:
    try:
        return db.session.execute(sa.text('SELECT version_num FROM alembic_version')).scalar()
    except Exception:
        db.session.rollback()
        return None


def _migration_head() -> str | None:
    try:
        from alembic.script import ScriptDirectory
        config = current_app.extensions['migrate'].migrate.get_config()
        return ScriptDirectory.from_config(config).get_current_head()
    except Exception:
        return None


def _package(name: str) -> str | None:
    try:
        return package_version(name)
    except PackageNotFoundError:
        return None


def _db_server_version() -> str | None:
    dialect = db.engine.dialect.name
    try:
        if dialect == 'postgresql':
            return db.session.execute(sa.text('SHOW server_version')).scalar()
        if dialect == 'sqlite':
            return db.session.execute(sa.text('SELECT sqlite_version()')).scalar()
    except Exception:
        db.session.rollback()
    return None


@bp.route('/system/version', methods=['GET'])
@login_required
def get_system_version():
    return success(version_info())


@bp.route('/system/info', methods=['GET'])
@login_required
def get_system_info():
    if not current_user.is_system_admin:
        return error('System admin access required', 403)

    revision = _db_revision()
    head = _migration_head()
    return success({
        **version_info(),
        'database': {
            'dialect': db.engine.dialect.name,
            'server_version': _db_server_version(),
            'revision': revision,
            'head': head,
            'up_to_date': None if not (revision and head) else revision == head,
        },
        'runtime': {
            'python': platform.python_version(),
            'flask': _package('flask'),
            'sqlalchemy': sa.__version__,
            'environment': current_app.config.get('ENV') or ('development' if current_app.debug else 'production'),
        },
    })