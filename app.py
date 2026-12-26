from flask import Flask, render_template
from pymongo.errors import PyMongoError
from config import Config
from extensions import login_manager, mongo
from models.user import User
from routes.admin import admin_bp
from routes.auth import auth_bp
from routes.main import main_bp
from routes.student import student_bp
from utils.db_init import init_db_indexes


def create_app(config_class=Config):
    """Create and configure the SIMS Flask application."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Initialize extensions
    mongo.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please sign in to access this page."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        return User.get_by_id(user_id)

    # Register route blueprints
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(admin_bp)

    @app.errorhandler(403)
    def forbidden_error(_error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found_error(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def request_too_large_error(_error):
        return render_template("errors/413.html"), 413

    # Ensure database indexes exist on startup when MongoDB is reachable
    with app.app_context():
        try:
            init_db_indexes()
        except PyMongoError as exc:
            app.logger.warning("Could not initialize MongoDB indexes on startup: %s", exc)

    @app.cli.command("init-db")
    def init_db_command():
        """Create MongoDB indexes for SIMS collections."""
        init_db_indexes()
        print("MongoDB indexes initialized.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=app.config["DEBUG"])
