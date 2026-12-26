import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    """Base configuration settings for the SIMS Flask application."""

    SECRET_KEY = os.getenv("SECRET_KEY", "dev-fallback-secret-key")
    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/sims_db")
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024 + 64 * 1024
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
