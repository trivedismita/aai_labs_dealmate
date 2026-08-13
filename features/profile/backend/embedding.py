"""Deterministic taste embedding — T283887743.

Replaces the dummy [0.1]*384 with a hash-based vector so that:
- Same (categories, attributes, brands, merchants, price, budget) → same vector (deterministic, testable)
- Different inputs → different vectors (cosine retrieval will rank differently)
- No ML model required for MVP; Kimi K3 can be swapped later without changing the interface.

The vector is L2-normalized so cosine = dot product.
"""

from __future__ import annotations

import hashlib
import math
import struct

from backend.app.db.types import VECTOR_DIM


def _hash_to_floats(seed: str, dim: int = VECTOR_DIM) -> list[float]:
    """Deterministically expand a seed string to `dim` floats in [-1, 1]."""
    out: list[float] = []
    counter = 0
    while len(out) < dim:
        h = hashlib.sha256(f"{seed}:{counter}".encode("utf-8")).digest()
        # Each sha256 gives 32 bytes → 8 floats (4 bytes each)
        for i in range(0, len(h), 4):
            if len(out) >= dim:
                break
            chunk = h[i : i + 4]
            # Interpret as unsigned int, map to [-1, 1]
            uint = struct.unpack(">I", chunk)[0]
            # Map 0..2^32-1 → -1..1
            f = (uint / 4294967295.0) * 2.0 - 1.0
            out.append(f)
        counter += 1
    return out[:dim]


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        return vec
    return [x / norm for x in vec]


def compute_explicit_vector(
    categories: list[str],
    attributes: list[str],
    brands: list[str],
    merchants: list[str],
    price_min: str | None,
    price_max: str | None,
    currency: str | None,
    budget_preference: str | None,
) -> list[float]:
    """Explicit taste vector from onboarding — deterministic, no behavioral data."""
    # Canonical seed: sorted, lowercased, joined
    parts: list[str] = []
    if categories:
        parts.append("cats:" + ",".join(sorted(s.lower() for s in categories)))
    if attributes:
        parts.append("attrs:" + ",".join(sorted(s.lower() for s in attributes)))
    if brands:
        parts.append("brands:" + ",".join(sorted(s.lower() for s in brands)))
    if merchants:
        parts.append("merch:" + ",".join(sorted(s.lower() for s in merchants)))
    if price_min is not None:
        parts.append(f"pmin:{price_min}")
    if price_max is not None:
        parts.append(f"pmax:{price_max}")
    if currency:
        parts.append(f"cur:{currency.lower()}")
    if budget_preference:
        parts.append(f"budget:{budget_preference.lower()}")
    seed = "|".join(parts) if parts else "empty"
    raw = _hash_to_floats(f"explicit:{seed}")
    return _l2_normalize(raw)


def compute_taste_vector(
    explicit_vector: list[float] | None,
    behavioral_events: list[dict] | None = None,
    alpha: float = 0.85,
) -> list[float]:
    """Taste vector = lerp(explicit, behavioral). For MVP, behavioral is optional.

    If no behavioral events, returns explicit. Otherwise nudges explicit toward
    behavioral centroid (simple average of event deal vectors — stubbed as hash of event deal_ids).
    alpha = weight of explicit (0.85 keeps onboarding dominant).
    """
    if explicit_vector is None:
        # Fallback to explicit from empty
        return compute_explicit_vector([], [], [], [], None, None, None, None)
    if not behavioral_events:
        return explicit_vector
    # Stub behavioral centroid: hash deal_ids
    deal_ids = sorted(e.get("deal_id", "") for e in behavioral_events)
    seed = "behav:" + ",".join(deal_ids)
    behav_raw = _hash_to_floats(seed)
    behav = _l2_normalize(behav_raw)
    # Lerp and renormalize
    mixed = [alpha * e + (1 - alpha) * b for e, b in zip(explicit_vector, behav)]
    return _l2_normalize(mixed)
