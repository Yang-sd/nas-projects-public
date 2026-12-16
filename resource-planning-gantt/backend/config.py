from __future__ import annotations

import os


class Config:
    APP_NAME = "Resource Planning API"
    SECRET_KEY = os.environ["SECRET_KEY"]
    JSON_AS_ASCII = False
    # Keep deploy-time credentials out of Git. Fresh databases read the initial
    # admin password from the environment, while existing databases should be
    # rotated with `backend.manage set-password`.
    ADMIN_INITIAL_PASSWORD = os.environ["ADMIN_INITIAL_PASSWORD"]
    SQLALCHEMY_DATABASE_URI = os.environ["DATABASE_URL"]
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 3600,
    }
    SEED_ON_START = os.environ.get("SEED_ON_START", "true").lower() == "true"
    APP_TIMEZONE = os.environ.get("APP_TIMEZONE", "Asia/Shanghai")
    AUTH_TOKEN_MAX_AGE_SECONDS = int(os.environ.get("AUTH_TOKEN_MAX_AGE_SECONDS", str(7 * 24 * 60 * 60)))
    AUTH_COOKIE_NAME = os.environ.get("AUTH_COOKIE_NAME", "resource_planning_auth")
    AVATAR_UPLOAD_MAX_BYTES = int(os.environ.get("AVATAR_UPLOAD_MAX_BYTES", str(10 * 1024 * 1024)))
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH", str(16 * 1024 * 1024)))
    LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_LOCK_SECONDS = int(os.environ.get("LOGIN_LOCK_SECONDS", str(10 * 60)))
    # The central account center owns credentials and browser sessions. Gantt
    # keeps only a shadow account row for product roles and audit attribution.
    ACCOUNT_CENTER_ENABLED = os.environ.get("ACCOUNT_CENTER_ENABLED", "false").lower() in {"1", "true", "yes", "on"}
    ACCOUNT_CENTER_DATABASE_PATH = os.environ.get("ACCOUNT_CENTER_DATABASE_PATH", "")
    ACCOUNT_CENTER_DATABASE_URL = os.environ.get("ACCOUNT_CENTER_DATABASE_URL", "")
    ACCOUNT_CENTER_COOKIE_NAME = os.environ.get("ACCOUNT_CENTER_COOKIE_NAME", "exampleuser_session")
    ACCOUNT_CENTER_COOKIE_DOMAIN = os.environ.get("ACCOUNT_CENTER_COOKIE_DOMAIN", "")
    ACCOUNT_CENTER_SHARED_SECRET = os.environ.get("ACCOUNT_CENTER_SHARED_SECRET", "")
    ACCOUNT_CENTER_DEFAULT_RETURN_URL = os.environ.get("ACCOUNT_CENTER_DEFAULT_RETURN_URL", "/")
    ACCOUNT_CENTER_ALLOWED_RETURN_HOSTS = os.environ.get(
        "ACCOUNT_CENTER_ALLOWED_RETURN_HOSTS",
        "gantt.example.com,ideas.example.com,news.example.com,faceswap.example.com,image.example.com,codex.example.com,tts.example.com",
    )
