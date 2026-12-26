from flask import Blueprint, jsonify, render_template
from pymongo.errors import PyMongoError
from extensions import mongo

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def home():
    """Render the SIMS welcome page."""
    return render_template("index.html")


@main_bp.route("/health")
def health():
    """Verify Flask app and MongoDB database connectivity."""
    try:
        mongo.cx.admin.command("ping")
        return jsonify({"status": "ok", "message": "SIMS is running!", "database": "connected"})
    except PyMongoError as exc:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "SIMS is running, but MongoDB is unreachable.",
                    "database": "disconnected",
                    "detail": str(exc),
                }
            ),
            503,
        )
