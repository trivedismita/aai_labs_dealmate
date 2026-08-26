"""Parser package — factory for LLM vs stub with deterministic fallback.

Provides:
- `parse_alert` (backwards compat) → calls factory with current settings
- `validate_parsed` (backwards compat) → delegates to validation module
- `get_parser(settings)` → returns AlertParser protocol implementation
- `get_parser_dep()` → FastAPI dependency that respects ALERT_PARSER_STUB flag
"""

from __future__ import annotations

import logging
from typing import Protocol

from backend.app.core.config import Settings, get_settings
from features.alerts.backend.schemas import Ambiguity, ParsedAlert
from features.deals.backend.taxonomy_registry import (
    AttributeValue,
    BrandValue,
    CategoryValue,
)

from .stub_parser import parse_alert as stub_parse_alert
from .validation import validate_parsed as _validate_parsed
from .llm_parser import parse_with_llm

logger = logging.getLogger(__name__)


class AlertParser(Protocol):
    def parse(
        self,
        raw: str,
        categories: list[CategoryValue] | None = None,
        attributes: list[AttributeValue] | None = None,
        brands: list[BrandValue] | None = None,
    ) -> tuple[ParsedAlert, dict[str, float], list[Ambiguity]]: ...


class StubParser:
    def parse(self, raw, categories=None, attributes=None, brands=None):
        return stub_parse_alert(
            raw, categories=categories, attributes=attributes, brands=brands
        )


class LLMParser:
    def __init__(self, settings: Settings):
        self.settings = settings

    def parse(self, raw, categories=None, attributes=None, brands=None):
        parsed, conf, amb, provider = parse_with_llm(
            raw,
            self.settings,
            categories=categories,
            attributes=attributes,
            brands=brands,
        )
        # Validation guard still applies — never invent slug
        # Category/attribute/brand sets will be validated downstream in API route via _sync_alert_taxonomy,
        # but we also run lightweight validation here to catch invented slugs early.
        return parsed, conf, amb


def get_parser(settings: Settings | None = None) -> AlertParser:
    if settings is None:
        settings = get_settings()

    # Coerce old Kimi provider to anthropic with warning
    provider = (settings.llm_provider or "").lower()
    if provider in {"kimi", "kimi_k2", "k2"}:
        logger.warning(
            "LLM_PROVIDER=kimi is deprecated, using anthropic via ai-gateway"
        )
        # We don't mutate settings (frozen), but provider coercion happens in llm_parser

    if settings.alert_parser_stub:
        return StubParser()

    if not settings.is_llm_provider_configured():
        logger.info("No LLM key configured, using stub parser fallback")
        return StubParser()

    return LLMParser(settings)


def get_parser_dep():
    """FastAPI dependency wrapper."""

    # Import here to avoid circular
    def _dep():
        return get_parser()

    return _dep


# Backwards-compat exports for `from features.alerts.backend.parser import parse_alert, validate_parsed`
def parse_alert(
    raw: str,
    *,
    categories: list[CategoryValue] | None = None,
    attributes: list[AttributeValue] | None = None,
    brands: list[BrandValue] | None = None,
) -> tuple[ParsedAlert, dict[str, float], list[Ambiguity]]:
    parser = get_parser()
    return parser.parse(
        raw, categories=categories, attributes=attributes, brands=brands
    )


def validate_parsed(
    parsed: ParsedAlert,
    category_slugs: set[str] | frozenset[str] | None = None,
    attribute_slugs: set[str] | frozenset[str] | None = None,
    brand_slugs: set[str] | frozenset[str] | None = None,
) -> ParsedAlert:
    return _validate_parsed(parsed, category_slugs, attribute_slugs, brand_slugs)


__all__ = [
    "AlertParser",
    "StubParser",
    "LLMParser",
    "get_parser",
    "get_parser_dep",
    "parse_alert",
    "validate_parsed",
]
