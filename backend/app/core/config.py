"""Runtime settings, read from the environment described in `.env.example`."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def _flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL", "postgresql://dealmate:dealmate@localhost:5432/dealmate"
        )
    )
    csrf_secret: str = field(
        default_factory=lambda: os.getenv("CSRF_SECRET", "dev-csrf-secret-change-me")
    )
    frontend_origin: str = field(
        default_factory=lambda: os.getenv("FRONTEND_ORIGIN", "http://localhost:3000")
    )
    auth_cookie_secure: bool = field(
        default_factory=lambda: _flag("AUTH_COOKIE_SECURE", "1")
    )

    # Service stubs. API spec §7 — every external client sits behind an interface
    # with a deterministic default so the backend is testable without Kimi K3.
    extraction_stub: bool = field(default_factory=lambda: _flag("EXTRACTION_STUB", "1"))
    embedding_stub: bool = field(default_factory=lambda: _flag("EMBEDDING_STUB", "1"))
    email_stub: bool = field(default_factory=lambda: _flag("EMAIL_STUB", "1"))

    kimi_api_key: str | None = field(
        default_factory=lambda: os.getenv("KIMI_API_KEY") or None
    )
    resend_api_key: str | None = field(
        default_factory=lambda: os.getenv("RESEND_API_KEY") or None
    )


def get_settings() -> Settings:
    return Settings()
