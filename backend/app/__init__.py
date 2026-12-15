import os
from flask import Flask, Response
from werkzeug.middleware.proxy_fix import ProxyFix
from app.extensions import db, migrate, login_manager, cors
from config import config
from app.request import CoercingRequest
from app.search_index import include_object


def create_app(config_name: str = None) -> Flask:
    app = Flask(__name__)
    app.request_class = CoercingRequest

    config_name = config_name or os.environ.get('FLASK_ENV', 'default')
    app.config.from_object(config[config_name])

    # Trust reverse proxy headers (OpenShift route, nginx, etc.)
    # x_for=1: trust X-Forwarded-For, x_proto=1: trust X-Forwarded-Proto (HTTPS)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db, include_object=include_object)

    login_manager.init_app(app)

    @login_manager.unauthorized_handler
    def unauthorized():
        return Response(status=401)

    from app.services import identifier_minting  # noqa: F401

    # CORS — allow the Vite dev server to make credentialed requests
    cors.init_app(app, resources={
        r'/api/*': {
            'origins': app.config.get('CORS_ORIGINS', ['http://localhost:5173']),
            'supports_credentials': True,
            'allow_headers': ['Content-Type', 'X-Requested-With'],
            'methods': ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'],
        }
    })

    login_manager.login_view = 'v1.login'

    with app.app_context():
        from app.models import User

        @login_manager.user_loader
        def load_user(user_id):
            return User.query.get(int(user_id))

        from app.api.v1 import bp as api_v1_bp
        app.register_blueprint(api_v1_bp, url_prefix='/api/v1')

        from app.cli import register_commands
        from app.visual_arkiv_import import register_visual_arkiv_import
        from app.testdata_import import register_testdata_import
        from app.location_structure_import import register_location_structure_import
        register_commands(app)
        register_visual_arkiv_import(app)
        register_testdata_import(app)
        register_location_structure_import(app)


        # Serve React SPA in production
        frontend_dist = os.path.join(os.path.dirname(__file__), '..', 'frontend', 'dist')
        if os.path.isdir(frontend_dist):
            from flask import send_from_directory

            @app.route('/', defaults={'path': ''})
            @app.route('/<path:path>')
            def serve_spa(path):
                if path.startswith('api/'):
                    from flask import abort
                    abort(404)
                full = os.path.join(frontend_dist, path)
                if path and os.path.exists(full):
                    return send_from_directory(frontend_dist, path)
                return send_from_directory(frontend_dist, 'index.html')

    return app