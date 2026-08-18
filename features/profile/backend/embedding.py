"""Embeddings for retrieval — API spec §7, §F5.

Deals and taste profiles have to live in **one** vector space or `<=>` is
meaningless, so everything here goes through `embed_text`. A deal is embedded
from its title plus its taxonomy; a taste profile from the taxonomy the user
picked. They share a token vocabulary, which is what makes the cosine between
them mean anything.

Why not the previous implementation
-----------------------------------
It hashed the whole sorted slug set as one string. That is a fine way to build
a deterministic id and a useless way to build an embedding — a hash destroys
locality by design, which is exactly the property cosine needs:

    identical inputs      +1.0000
    + one extra attribute -0.0806
    completely unrelated  -0.0413

A near-identical profile scored no closer than an unrelated one. Retrieval on
those vectors would have sorted randomly while looking principled.

What this does instead
----------------------
Feature hashing (the "hashing trick") over word unigrams: tokenise, hash each
token to a dimension, hash again for a sign, accumulate with sublinear term
frequency, L2-normalise. Slugs are split into words — `electronics.tv` becomes
`electronics` and `tv` — so a taste profile written in taxonomy terms overlaps
a deal title written in English. That bridge is the whole point: with real RSS
data most deals land in the catch-all `electronics` category, so category
matching alone cannot rank them and the title text has to carry the signal.

Its limit, stated plainly: this is **lexical, not semantic**. "Headphones" and
"earbuds" share no token and will not match. A real text embedder fixes that
and drops in behind `get_embedder()` without touching a caller — set
`EMBEDDING_STUB=0` and `KIMI_API_KEY`.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Protocol

from backend.app.db.types import VECTOR_DIM

#: Words that appear in half of all deal titles and carry no preference signal.
STOPWORDS = frozenset(
    ["a", "an", "the", "and", "or", "of", "for", "with", "to", "in", "on", "at", "by", "from", "is", "are", "was", "were", "be", "been", "new", "free", "ship", "shipping", "deal", "deals", "sale", "save", "off", "pack", "pk", "ct", "oz", "set", "piece", "prime", "member", "members", "today", "only", "now", "get", "more", "plus", "w", "via", "up", "you", "your"]
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    """The §7 seam. Every external client sits behind an interface with a
    deterministic default so the backend is testable without the model."""

    def embed(self, text: str) -> list[float]: ...


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens, stopwords and single characters dropped.

    Slug separators are treated as spaces so `electronics.tv` and `65-inch`
    contribute `electronics`, `tv`, `65`, `inch` — the tokens a human-written
    title would also produce.
    """
    cleaned = text.lower().replace(".", " ").replace("-", " ").replace("_", " ")
    return [
        token
        for token in _TOKEN_RE.findall(cleaned)
        if len(token) > 1 and token not in STOPWORDS
    ]


class HashedLexicalEmbedder:
    """Deterministic, dependency-free, and genuinely comparable under cosine."""

    def __init__(self, dim: int = VECTOR_DIM) -> None:
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        counts = Counter(tokenize(text))
        for token, count in counts.items():
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dim
            # A second hash picks the sign. Signed hashing makes collisions
            # cancel on average instead of always inflating a dimension.
            sign = 1.0 if digest[4] & 1 else -1.0
            # Sublinear tf: a title repeating "4K" three times is not three
            # times as much about 4K.
            vector[index] += sign * (1.0 + math.log(count))
        return _l2_normalize(vector)


class RemoteEmbedder:
    """A hosted text-embedding model (§11 Q3: Kimi K3, dimension pending).

    Deliberately not a silent fallback: if it is configured and unreachable,
    callers get an error rather than vectors from a different space than the
    ones already in the database. Mixing spaces produces nonsense rankings that
    look like a ranking bug rather than a configuration one.
    """

    def __init__(self, api_key: str, dim: int = VECTOR_DIM) -> None:
        self.api_key = api_key
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        raise NotImplementedError(
            "No hosted embedding client is wired yet. §11 Q3 has to settle the "
            "model and its dimension first — set VECTOR_DIM to match and replay "
            "migration 0002, because changing N is a table rewrite. Until then "
            "run with EMBEDDING_STUB=1."
        )


def get_embedder() -> Embedder:
    """Pick the embedder from configuration. One call site for the swap."""
    from backend.app.core.config import get_settings

    settings = get_settings()
    if not settings.embedding_stub and settings.kimi_api_key:
        return RemoteEmbedder(settings.kimi_api_key)
    return HashedLexicalEmbedder()


def embed_text(text: str) -> list[float]:
    return get_embedder().embed(text)


# --------------------------------------------------------------------------- #
# Document builders — deals and tastes must be described the same way
# --------------------------------------------------------------------------- #


def deal_document(
    title: str,
    category_slug: str | None = None,
    attributes: list[str] | None = None,
    brand_slug: str | None = None,
    merchant_id: str | None = None,
    description: str | None = None,
) -> str:
    """The text a deal is embedded from.

    The taxonomy terms are repeated so a curated category outweighs an
    incidental word in a marketing title.
    """
    parts = [title or ""]
    if description:
        parts.append(description[:400])
    for slug in filter(None, [category_slug, brand_slug, merchant_id]):
        parts.extend([slug] * 2)
    for attribute in attributes or []:
        parts.extend([attribute] * 2)
    return " ".join(parts)


def taste_document(
    categories: list[str],
    attributes: list[str],
    brands: list[str],
    merchants: list[str],
) -> str:
    """The text a taste profile is embedded from — the same vocabulary a deal
    document uses, so the two are comparable."""
    parts: list[str] = []
    for slug in categories:
        parts.extend([slug] * 3)  # the strongest statement of intent
    for slug in attributes:
        parts.extend([slug] * 2)
    parts.extend(brands)
    parts.extend(merchants)
    return " ".join(parts)


def embed_deal(
    title: str,
    category_slug: str | None = None,
    attributes: list[str] | None = None,
    brand_slug: str | None = None,
    merchant_id: str | None = None,
    description: str | None = None,
) -> list[float]:
    return embed_text(
        deal_document(title, category_slug, attributes, brand_slug, merchant_id, description)
    )


# --------------------------------------------------------------------------- #
# Taste vectors — §F5
# --------------------------------------------------------------------------- #


def compute_explicit_vector(
    categories: list[str],
    attributes: list[str],
    brands: list[str],
    merchants: list[str],
    price_min: str | None = None,
    price_max: str | None = None,
    currency: str | None = None,
    budget_preference: str | None = None,
) -> list[float]:
    """The onboarding answers as a vector. Deterministic: same answers in, same
    vector out.

    Price is not embedded. It is a hard filter with an exact answer in
    `taste_profiles.price_max`, and smearing it across hashed dimensions would
    turn a precise constraint into a fuzzy one.
    """
    return embed_text(
        taste_document(
            [c.lower() for c in categories or []],
            [a.lower() for a in attributes or []],
            [b.lower() for b in brands or []],
            [m.lower() for m in merchants or []],
        )
    )


def compute_taste_vector(
    explicit_vector: list[float] | None,
    behavioral_vectors: list[list[float]] | None = None,
    alpha: float = 0.85,
) -> list[float]:
    """Blend the onboarding anchor with what the user actually engages with.

    §F5: the explicit vector stays dominant at alpha=0.85, so behaviour nudges
    the ranking rather than replacing what the user told us. Keeping the anchor
    separate in `explicit_vector` is what makes drift reversible.

    `behavioral_vectors` are the embeddings of deals the user saved or voted on
    — real vectors from the same space, not a hash of their ids.
    """
    if explicit_vector is None:
        return [0.0] * VECTOR_DIM
    usable = [v for v in (behavioral_vectors or []) if v and any(v)]
    if not usable:
        return explicit_vector

    centroid = [sum(values) / len(usable) for values in zip(*usable)]
    centroid = _l2_normalize(centroid)
    blended = [alpha * e + (1 - alpha) * b for e, b in zip(explicit_vector, centroid)]
    return _l2_normalize(blended)


def _l2_normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        return vector
    return [x / norm for x in vector]
