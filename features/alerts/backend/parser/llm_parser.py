"""LLM parser — Claude/Gemini/Meta-Gen via ai-gateway + OpenAI compat.

Supports:
- Anthropic Claude via SDK `messages.create` + httpx fallback to ai-gateway
- Gemini native `generateContent?key=`
- Meta Gen (Llama) via OpenAI-compatible `/chat/completions` with Bearer token
  (key format LLM|...)
- Generic OpenAI-compatible 3p model

Fallback: stub_parser when LLM unavailable, timeout, or parse failure.
No internal tokens (llm/parse/validation) ever leak as ambiguity chips.

Latency logging + provider auto-coercion.
"""

from __future__ import annotations

import json
import logging
import re
import time
from decimal import Decimal
from typing import Any

import httpx

from backend.app.core.config import Settings
from features.alerts.backend.schemas import Ambiguity, ParsedAlert
from features.deals.backend.taxonomy_registry import (
    AttributeValue,
    BrandValue,
    CategoryValue,
)
from .prompts import build_system_prompt, build_user_message
from .stub_parser import parse_alert as stub_parse_alert
from .validation import _normalize_price

logger = logging.getLogger(__name__)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)
_NEGATIVE_RE = re.compile(r"-\s*\$?\s*\d|\$\s*-\s*\d")


def _strip_fences(text: str) -> str:
    # Remove markdown code fences if present
    match = _JSON_FENCE_RE.search(text)
    if match:
        return match.group(1).strip()
    # Also strip leading/trailing ```
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        # remove first and last fence lines
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return stripped


def _parse_llm_json(raw_text: str) -> dict[str, Any] | None:
    try:
        cleaned = _strip_fences(raw_text)
        # Some models wrap with extra text, try to extract first JSON object
        if not cleaned.startswith("{"):
            # Find first { and last }
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end != -1 and end > start:
                cleaned = cleaned[start : end + 1]
        data = json.loads(cleaned)
        if not isinstance(data, dict):
            return None
        return data
    except Exception:
        return None


def _normalize_llm_parsed(data: dict[str, Any]) -> ParsedAlert | None:
    try:
        # Expect keys: category, attributes, brand, max_price
        category = data.get("category")
        attributes = data.get("attributes") or []
        brand = data.get("brand")
        max_price = data.get("max_price")

        if category == "":
            category = None
        if brand == "":
            brand = None
        if max_price == "":
            max_price = None

        # Normalize attributes list
        if not isinstance(attributes, list):
            attributes = []
        attributes = [str(a).strip() for a in attributes if a]

        # Normalize price via shared helper (handles negatives)
        if max_price is not None:
            max_price_str = str(max_price)
            if _NEGATIVE_RE.search(max_price_str):
                max_price = None
            else:
                max_price = _normalize_price(max_price_str)

        return ParsedAlert(
            category=category,
            attributes=attributes,
            max_price=max_price,
            currency="USD",
            brand=brand,
        )
    except Exception:
        return None


# --------------------------------------------------------------
# Anthropic (Claude)
# --------------------------------------------------------------


def _call_anthropic_sdk(
    system_prompt: str,
    user_message: str,
    settings: Settings,
) -> str | None:
    try:
        import anthropic  # type: ignore

        client = anthropic.Anthropic(
            api_key=settings.anthropic_api_key,
            base_url=settings.anthropic_base_url or None,
        )
        # SDK requires max_tokens
        msg = client.messages.create(
            model=settings.anthropic_model,
            max_tokens=500,
            temperature=0.2,
            system=system_prompt,
            messages=[{"role": "user", "content": user_message}],
            timeout=5.0,
        )
        # content is list of blocks
        if hasattr(msg, "content") and msg.content:
            block = msg.content[0]
            if hasattr(block, "text"):
                return block.text
            if isinstance(block, dict) and "text" in block:
                return block["text"]
        return None
    except Exception as exc:
        logger.debug(f"Anthropic SDK call failed: {exc}")
        return None


def _call_anthropic_httpx(
    system_prompt: str,
    user_message: str,
    settings: Settings,
) -> str | None:
    try:
        url = f"{settings.anthropic_base_url.rstrip('/')}/messages"
        headers = {
            "x-api-key": settings.anthropic_api_key or "",
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": settings.anthropic_model,
            "max_tokens": 500,
            "temperature": 0.2,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_message}],
        }
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            # Extract text from content blocks
            content = data.get("content") or []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    return block.get("text")
                if isinstance(block, dict) and "text" in block:
                    return block["text"]
            return None
    except Exception as exc:
        logger.debug(f"Anthropic httpx call failed: {exc}")
        return None


# --------------------------------------------------------------
# Gemini
# --------------------------------------------------------------


def _call_gemini_httpx(
    system_prompt: str,
    user_message: str,
    settings: Settings,
) -> str | None:
    try:
        # Gemini uses ?key= query param and contents array with role
        model = settings.gemini_model
        base = settings.google_base_url.rstrip("/")
        url = f"{base}/models/{model}:generateContent?key={settings.google_api_key}"
        # Gemini combines system + user: system as first content? Use systemInstruction
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_message}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 500},
        }
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return None
            parts = candidates[0].get("content", {}).get("parts") or []
            texts = [p.get("text", "") for p in parts if isinstance(p, dict)]
            return "\n".join(texts) if texts else None
    except Exception as exc:
        logger.debug(f"Gemini httpx call failed: {exc}")
        return None


# --------------------------------------------------------------
# Meta Gen (Llama) + OpenAI-compatible
# --------------------------------------------------------------


def _call_openai_compatible_httpx(
    system_prompt: str,
    user_message: str,
    api_key: str,
    base_url: str,
    model: str,
) -> str | None:
    try:
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "temperature": 0.2,
            "max_tokens": 500,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
        }
        with httpx.Client(timeout=8.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return None
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, str):
                return content
            # Some providers return list of content parts
            if isinstance(content, list):
                texts = []
                for part in content:
                    if isinstance(part, dict) and "text" in part:
                        texts.append(part["text"])
                    elif isinstance(part, str):
                        texts.append(part)
                return "\n".join(texts) if texts else None
            return None
    except Exception as exc:
        logger.debug(f"OpenAI-compatible ({base_url}) call failed: {exc}")
        return None


def _call_meta_gen_httpx(
    system_prompt: str,
    user_message: str,
    settings: Settings,
) -> str | None:
    if not settings.meta_gen_api_key:
        return None
    return _call_openai_compatible_httpx(
        system_prompt,
        user_message,
        api_key=settings.meta_gen_api_key,
        base_url=settings.meta_gen_base_url,
        model=settings.meta_gen_model,
    )


def _call_openai_httpx(
    system_prompt: str,
    user_message: str,
    settings: Settings,
) -> str | None:
    if not settings.openai_api_key:
        return None
    return _call_openai_compatible_httpx(
        system_prompt,
        user_message,
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_model,
    )


# --------------------------------------------------------------
# Main LLM entry
# --------------------------------------------------------------


def parse_with_llm(
    raw: str,
    settings: Settings,
    categories: list[CategoryValue] | None = None,
    attributes: list[AttributeValue] | None = None,
    brands: list[BrandValue] | None = None,
) -> tuple[ParsedAlert, dict[str, float], list[Ambiguity], str | None]:
    """Try LLM providers in order of settings.llm_provider, with stub fallback.

    Returns parsed, confidence, ambiguities, provider_used (or None if fallback).
    Never returns internal tokens as ambiguities.
    """
    start = time.time()

    # Build taxonomy lists for prompt (optional, uses seed if None)
    from features.deals.backend.taxonomy import ATTRIBUTES, BRANDS, CATEGORIES

    if categories is None:
        cat_slugs = [c.slug for c in CATEGORIES if c.parent_slug is not None]
    else:
        cat_slugs = [c.slug for c in categories if c.parent is not None]

    if attributes is None:
        attr_slugs = [a.slug for a in ATTRIBUTES]
    else:
        attr_slugs = [a.slug for a in attributes]

    if brands is None:
        brand_slugs = [b.slug for b in BRANDS]
    else:
        brand_slugs = [b.slug for b in brands]

    system_prompt = build_system_prompt(cat_slugs, attr_slugs, brand_slugs)
    user_message = build_user_message(raw)

    provider = (settings.llm_provider or "anthropic").lower()
    # Normalize aliases
    if provider in {"claude"}:
        provider = "anthropic"
    if provider in {"google"}:
        provider = "gemini"
    if provider in {"meta_gen", "metagen", "llm", "llama", "meta"}:
        provider = "meta"

    raw_response: str | None = None
    provider_used: str | None = None

    # Order: try requested provider first, then fallback chain anthropic->gemini->meta->openai
    def try_provider(p: str) -> str | None:
        if p == "anthropic":
            if not settings.anthropic_api_key:
                return None
            # SDK first then httpx
            resp = _call_anthropic_sdk(system_prompt, user_message, settings)
            if resp is None:
                resp = _call_anthropic_httpx(system_prompt, user_message, settings)
            return resp
        if p == "gemini":
            if not settings.google_api_key:
                return None
            return _call_gemini_httpx(system_prompt, user_message, settings)
        if p == "meta":
            if not settings.meta_gen_api_key:
                return None
            return _call_meta_gen_httpx(system_prompt, user_message, settings)
        if p == "openai":
            if not settings.openai_api_key:
                return None
            return _call_openai_httpx(system_prompt, user_message, settings)
        return None

    # Try primary
    raw_response = try_provider(provider)
    if raw_response is not None:
        provider_used = provider

    # Fallback chain if primary failed
    if raw_response is None:
        for fallback in ["anthropic", "gemini", "meta", "openai"]:
            if fallback == provider:
                continue
            raw_response = try_provider(fallback)
            if raw_response is not None:
                provider_used = fallback
                break

    elapsed = time.time() - start
    if provider_used:
        logger.info(
            f"LLM parser provider={provider_used} model={getattr(settings, f'{provider_used}_model', 'unknown')} latency={elapsed:.2f}s for input={raw[:40]!r}"
        )

    if raw_response is not None:
        data = _parse_llm_json(raw_response)
        if data is not None:
            parsed = _normalize_llm_parsed(data)
            if parsed is not None:
                # Validate against taxonomy — never invent slug
                from .taxonomy_loader import suggest_similar

                ambiguities: list[Ambiguity] = []

                # Category
                if parsed.category and parsed.category not in cat_slugs:
                    suggestions = suggest_similar(parsed.category, cat_slugs)
                    ambiguities.append(
                        Ambiguity(
                            token=parsed.category,
                            reason=f"Unknown category '{parsed.category}'",
                            suggestions=suggestions or ["Include a product category"],
                        )
                    )
                    parsed = parsed.model_copy(update={"category": None})

                # Attributes
                valid_attrs = []
                for attr in parsed.attributes:
                    if attr in attr_slugs:
                        valid_attrs.append(attr)
                    else:
                        suggestions = suggest_similar(attr, attr_slugs)
                        ambiguities.append(
                            Ambiguity(
                                token=attr,
                                reason=f"Unknown attribute '{attr}'",
                                suggestions=suggestions,
                            )
                        )
                if len(valid_attrs) != len(parsed.attributes):
                    parsed = parsed.model_copy(update={"attributes": valid_attrs})

                # Brand
                if parsed.brand and parsed.brand not in brand_slugs:
                    suggestions = suggest_similar(parsed.brand, brand_slugs)
                    ambiguities.append(
                        Ambiguity(
                            token=parsed.brand,
                            reason=f"Unknown brand '{parsed.brand}'",
                            suggestions=suggestions,
                        )
                    )
                    parsed = parsed.model_copy(update={"brand": None})

                confidence = {
                    "category": 0.95 if parsed.category else 0.0,
                    "attributes": 0.9 if parsed.attributes else 0.4,
                    "max_price": 0.95 if parsed.max_price else 0.0,
                    "brand": 0.9 if parsed.brand else 0.0,
                }
                # Filter internal token leak
                filtered_amb = [
                    a
                    for a in ambiguities
                    if a.token.lower()
                    not in {"llm", "parse", "validation", "llm_parser"}
                ]
                return parsed, confidence, filtered_amb, provider_used

    # Fallback to deterministic stub without internal leak
    stub_parsed, stub_conf, stub_amb = stub_parse_alert(
        raw, categories=categories, attributes=attributes, brands=brands
    )
    # Filter out any internal tokens that might have leaked (defensive)
    filtered_amb = [
        a
        for a in stub_amb
        if a.token.lower() not in {"llm", "parse", "validation", "llm_parser"}
    ]
    return stub_parsed, stub_conf, filtered_amb, None
