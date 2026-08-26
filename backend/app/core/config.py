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
    #: Shared secret for the §6.8 internal jobs. Empty disables that surface
    #: entirely rather than leaving it open — see `require_internal_token`.
    internal_api_token: str = field(
        default_factory=lambda: os.getenv("INTERNAL_API_TOKEN", "").strip()
    )

    # An empty `deals` table serves the reference card instead of an empty list,
    # so a fresh clone renders something and the contract tests can assert on
    # `deals[0]` without a seeded database. Turn it off anywhere the difference
    # between "no deals" and "one fake deal" matters.
    feed_fixture_fallback: bool = field(
        default_factory=lambda: _flag("FEED_FIXTURE_FALLBACK", "1")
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

    # Ingestion – dynamic configurable (PR 23)
    # Allows tuning SlickDeals without redeploy: SLICKDEALS_POLL_INTERVAL_SECONDS=600
    # or PATCH /internal/ingest/rss/slickdeals_frontpage/config {ttl_minutes: 10}
    slickdeals_poll_interval_seconds: int = field(
        default_factory=lambda: int(
            os.getenv("SLICKDEALS_POLL_INTERVAL_SECONDS", "300")
        )
    )
    slickdeals_enabled: bool = field(
        default_factory=lambda: _flag("SLICKDEALS_ENABLED", "1")
    )
    ingestion_cron: str = field(
        default_factory=lambda: os.getenv("INGESTION_CRON", "rate(5 minutes)")
    )
    ingestion_cron_enabled: bool = field(
        default_factory=lambda: _flag("INGESTION_CRON_ENABLED", "1")
    )

    # LLM Parser — Phase 2 (Claude/Gemini/Meta-Gen via ai-gateway)
    # Kimi K3 removed per ADO-AMT infra https://ado-amt.internalmeta.com/aai-labs/infra
    # Gateway: ai-gateway.fbinfra.net. Stub fallback for local dev when keys missing.
    llm_provider: str = field(
        default_factory=lambda: (
            os.getenv("LLM_PROVIDER", "anthropic").strip().lower() or "anthropic"
        )
    )
    alert_parser_stub: bool = field(
        default_factory=lambda: _flag("ALERT_PARSER_STUB", "1")
    )

    anthropic_api_key: str | None = field(
        default_factory=lambda: os.getenv("ANTHROPIC_API_KEY") or None
    )
    anthropic_base_url: str = field(
        default_factory=lambda: os.getenv(
            "ANTHROPIC_BASE_URL", "https://anthropic.ai-gateway.fbinfra.net/v1"
        ).strip()
    )
    anthropic_model: str = field(
        default_factory=lambda: os.getenv(
            "ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022"
        ).strip()
    )

    google_api_key: str | None = field(
        default_factory=lambda: (
            os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or None
        )
    )
    google_base_url: str = field(
        default_factory=lambda: os.getenv(
            "GOOGLE_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
        ).strip()
    )
    gemini_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-1.5-flash").strip()
    )

    meta_gen_api_key: str | None = field(
        default_factory=lambda: (
            os.getenv("META_GEN_API_KEY")
            or os.getenv("LLM_API_KEY")
            or os.getenv("LLAMA_API_KEY")
            or os.getenv("LLAMA_API_TOKEN")
            or None
        )
    )
    meta_gen_base_url: str = field(
        default_factory=lambda: os.getenv(
            "META_GEN_BASE_URL", "https://llama.ai-gateway.fbinfra.net/v1"
        ).strip()
    )
    meta_gen_model: str = field(
        default_factory=lambda: os.getenv(
            "META_GEN_MODEL", "Llama-3.3-70B-Instruct"
        ).strip()
    )

    # Generic OpenAI-compatible (3p model) fallback
    openai_api_key: str | None = field(
        default_factory=lambda: os.getenv("OPENAI_API_KEY") or None
    )
    openai_base_url: str = field(
        default_factory=lambda: os.getenv(
            "OPENAI_BASE_URL", "https://api.openai.com/v1"
        ).strip()
    )
    openai_model: str = field(
        default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
    )

    def llm_api_key_resolved(self) -> str | None:
        provider = (self.llm_provider or "").lower()
        if provider in {"anthropic", "claude"}:
            return self.anthropic_api_key
        if provider in {"gemini", "google"}:
            return self.google_api_key
        if provider in {"meta", "meta_gen", "metagen", "llama", "llm"}:
            return self.meta_gen_api_key
        if provider in {"openai", "3p", "third_party"}:
            return self.openai_api_key
        # auto-detect first available
        return (
            self.anthropic_api_key
            or self.google_api_key
            or self.meta_gen_api_key
            or self.openai_api_key
        )

    def is_llm_provider_configured(self) -> bool:
        if self.alert_parser_stub:
            return False
        return self.llm_api_key_resolved() is not None


def get_settings() -> Settings:
    return Settings()
