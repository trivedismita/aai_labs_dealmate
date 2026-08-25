"""LLM-aware category classification with agent analysis fallback.

Enhances heuristic category hints with:
- Brand → category mapping
- Attribute → category mapping
- Token-overlap scoring
- Embedding similarity using hashed lexical embedder (same space as taste vectors)
- Optional Kimi LLM call when KIMI_API_KEY present and EXTRACTION_STUB=0

Goal: when we extract deals, populate correct fields and attributes, and pick
correct category based on product name using intelligent analysis, not just
substring matching.

This module is deterministic and testable without external LLM.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import urllib.request
from collections import Counter
from dataclasses import dataclass
from typing import Iterable

# Local import of taxonomy seeds for exhaustive list
try:
    from features.deals.backend.taxonomy import CATEGORIES as _TAX_CATEGORIES
    from features.deals.backend.taxonomy import BRANDS as _TAX_BRANDS
except Exception:
    _TAX_CATEGORIES = []
    _TAX_BRANDS = []

# Reuse embedding tokenizer from profile embedding (same logic)
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "for",
        "with",
        "to",
        "in",
        "on",
        "at",
        "by",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "new",
        "free",
        "ship",
        "shipping",
        "deal",
        "deals",
        "sale",
        "save",
        "off",
        "pack",
        "pk",
        "ct",
        "oz",
        "set",
        "piece",
        "prime",
        "member",
        "members",
        "today",
        "only",
        "now",
        "get",
        "more",
        "plus",
        "w",
        "via",
        "up",
        "you",
        "your",
    ]
)

VECTOR_DIM = 384  # same as backend.app.db.types


def _tokenize(text: str) -> list[str]:
    cleaned = text.lower().replace(".", " ").replace("-", " ").replace("_", " ")
    return [t for t in _TOKEN_RE.findall(cleaned) if len(t) > 1 and t not in _STOPWORDS]


def _embed(text: str) -> list[float]:
    """Hashed lexical embedder – same as profile embedding stub."""
    vec = [0.0] * VECTOR_DIM
    counts = Counter(_tokenize(text))
    for token, count in counts.items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "big") % VECTOR_DIM
        sign = 1.0 if digest[4] & 1 else -1.0
        vec[idx] += sign * (1.0 + math.log(count))
    # L2 normalize
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0:
        return vec
    return [x / norm for x in vec]


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


@dataclass(frozen=True)
class CategoryDefinition:
    slug: str
    label: str
    keywords: tuple[str, ...]
    parent: str | None = None


# Comprehensive taxonomy including seed + dynamic hints from service.py
# Each entry has extensive keywords for improved matching
_TAXONOMY_DEFS: tuple[CategoryDefinition, ...] = (
    # Electronics
    CategoryDefinition(
        "electronics.tv",
        "TV",
        (
            "tv",
            "television",
            "oled",
            "qled",
            "smart tv",
            "roku tv",
            "fire tv",
            "4k tv",
            "8k tv",
            "oled tv",
            "qled tv",
            "mini-led",
            "led tv",
            "lg oled",
            "samsung tv",
            "tcl tv",
        ),
        "electronics",
    ),
    CategoryDefinition(
        "electronics.laptop",
        "Laptop",
        (
            "laptop",
            "notebook",
            "macbook",
            "chromebook",
            "ultrabook",
            "thinkpad",
            "xps",
            "surface laptop",
            "gaming laptop",
            "business laptop",
            # Computer networking accessories — should be under Tech/Electronics, not Grocery
            "wifi adapter",
            "wi-fi adapter",
            "network adapter",
            "wireless adapter",
            "usb wifi",
            "usb adapter",
            "ac1300",
            "ac1200",
            "wifi dongle",
            "network card",
            "wireless card",
            "router",
            "modem",
            "mesh wifi",
            "wifi extender",
            "network extender",
        ),
        "electronics",
    ),
    CategoryDefinition(
        "electronics.audio",
        "Audio",
        (
            "headphone",
            "headphones",
            "earbud",
            "earbuds",
            "airpods",
            "airpod",
            "speaker",
            "soundbar",
            "bluetooth speaker",
            "wireless earbuds",
            "noise cancelling",
            "bose",
            "sony wh",
            "beats",
        ),
        "electronics",
    ),
    CategoryDefinition(
        "electronics.phone",
        "Phone",
        (
            "phone",
            "smartphone",
            "iphone",
            "galaxy s",
            "pixel",
            "android phone",
            "cell phone",
            "mobile phone",
        ),
        "electronics",
    ),
    CategoryDefinition(
        "electronics.wearable",
        "Wearable",
        (
            "watch",
            "smartwatch",
            "fitness tracker",
            "apple watch",
            "galaxy watch",
            "fitbit",
            "wearable",
        ),
        "electronics",
    ),
    CategoryDefinition(
        "custom.tablet",
        "Tablet",
        (
            "tablet",
            "ipad",
            "galaxy tab",
            "android tablet",
            "fire tablet",
            "tablet computer",
        ),
        "custom",
    ),
    # Home
    CategoryDefinition(
        "home.kitchen",
        "Kitchen",
        (
            "kitchen",
            "cookware",
            "knife",
            "blender",
            "air fryer",
            "coffee maker",
            "instant pot",
            "mixer",
            "toaster",
            "kettle",
            "pan",
            "pot",
            "cutting board",
            "tumbler",
            "bottle",
            "water bottle",
            "mug",
            "cup",
            "stanley",
            "yeti",
            "thermos",
            "insulated",
            "stainless steel",
        ),
        "home",
    ),
    CategoryDefinition(
        "home.furniture",
        "Furniture",
        (
            "furniture",
            "sofa",
            "couch",
            "desk",
            "chair",
            "table",
            "bed frame",
            "mattress",
            "dresser",
            "bookshelf",
            "office chair",
            "dining table",
        ),
        "home",
    ),
    CategoryDefinition(
        "home.appliance",
        "Appliance",
        (
            "appliance",
            "vacuum",
            "washer",
            "dryer",
            "refrigerator",
            "fridge",
            "dishwasher",
            "air purifier",
            "humidifier",
            "microwave",
            "robot vacuum",
            "dyson vacuum",
        ),
        "home",
    ),
    # Apparel
    CategoryDefinition(
        "apparel.mens",
        "Men's",
        (
            "mens",
            "men's",
            "men shirt",
            "men pants",
            "men jeans",
            "men jacket",
            "men hoodie",
            "men t-shirt",
        ),
        "apparel",
    ),
    CategoryDefinition(
        "apparel.womens",
        "Women's",
        (
            "womens",
            "women's",
            "women shirt",
            "women pants",
            "women dress",
            "women jacket",
            "leggings",
            "yoga pants",
            "women jeans",
        ),
        "apparel",
    ),
    CategoryDefinition(
        "apparel.shoes",
        "Shoes",
        (
            "shoes",
            "sneakers",
            "boots",
            "sandals",
            "running shoes",
            "nike",
            "adidas",
            "sneaker",
            "trainers",
            "loafers",
            "heels",
            "footwear",
        ),
        "apparel",
    ),
    # Gaming
    CategoryDefinition(
        "gaming.console",
        "Console",
        (
            "console",
            "playstation",
            "ps5",
            "ps4",
            "xbox",
            "nintendo switch",
            "switch console",
            "gaming console",
        ),
        "gaming",
    ),
    CategoryDefinition(
        "gaming.pc",
        "PC",
        (
            "gaming pc",
            "keyboard",
            "mouse",
            "gaming mouse",
            "gpu",
            "graphics card",
            "mechanical keyboard",
            "gaming keyboard",
            "pc parts",
            "wifi adapter",
            "network adapter",
            "wireless adapter",
            "usb wifi",
            "ac1300",
            "router",
            "computer accessory",
        ),
        "gaming",
    ),
    CategoryDefinition(
        "gaming.games",
        "Games",
        (
            "game",
            "video game",
            "pc game",
            "game download",
            "steam game",
            "ps5 game",
            "xbox game",
            "nintendo game",
        ),
        "gaming",
    ),
    # Outdoors
    CategoryDefinition(
        "outdoors.fitness",
        "Fitness",
        (
            "fitness",
            "treadmill",
            "exercise bike",
            "dumbbell",
            "yoga mat",
            "resistance band",
            "kettlebell",
            "workout",
        ),
        "outdoors",
    ),
    CategoryDefinition(
        "outdoors.camping",
        "Camping",
        (
            "camping",
            "tent",
            "sleeping bag",
            "hiking",
            "backpack",
            "camping chair",
            "lantern",
            "outdoor",
            "stanley",
            "yeti cooler",
        ),
        "outdoors",
    ),
    # Baby
    CategoryDefinition(
        "baby.gear",
        "Baby gear",
        (
            "baby",
            "diaper",
            "stroller",
            "car seat",
            "baby carrier",
            "baby formula",
            "baby food",
            "baby gear",
        ),
        "baby",
    ),
    # Grocery
    CategoryDefinition(
        "grocery.pantry",
        "Pantry",
        (
            "grocery",
            "coffee",
            "tea",
            "snack",
            "chocolate",
            "cookies",
            "olive oil",
            "honey",
            "peanut butter",
            "pantry",
            "green tea",
            "black tea",
            "espresso",
            "coffee beans",
            "matcha",
        ),
        "grocery",
    ),
    # Beauty
    CategoryDefinition(
        "beauty.skincare",
        "Skincare",
        (
            "skincare",
            "moisturizer",
            "serum",
            "sunscreen",
            "retinol",
            "lotion",
            "shampoo",
            "conditioner",
            "toothpaste",
            "face wash",
            "beauty",
            "cosmetic",
            "makeup",
        ),
        "beauty",
    ),
    # Tools
    CategoryDefinition(
        "tools.power",
        "Power tools",
        (
            "power tool",
            "drill",
            "saw",
            "sander",
            "tool kit",
            "dewalt",
            "power tools",
            "tool set",
            "driver",
        ),
        "tools",
    ),
    # Auto
    CategoryDefinition(
        "auto.parts",
        "Auto parts",
        (
            "auto part",
            "car part",
            "motor oil",
            "brake pad",
            "tires",
            "auto parts",
            "car accessory",
            "car parts",
        ),
        "auto",
    ),
    # Travel
    CategoryDefinition(
        "travel.luggage",
        "Luggage",
        (
            "luggage",
            "suitcase",
            "carry-on",
            "backpack",
            "duffel",
            "travel bag",
            "weekender",
            "hardside luggage",
            "tumbler travel",
        ),
        "travel",
    ),
    # Health & supplements – dynamic
    CategoryDefinition(
        "health.supplement",
        "Supplement",
        (
            "supplement",
            "vitamin",
            "multivitamin",
            "probiotic",
            "collagen",
            "omega",
            "fish oil",
            "magnesium",
            "protein",
            "creatine",
            "whey",
            "pre workout",
            "zinc",
            "vitamin d",
            "vitamin c",
            "gummy vitamin",
            "protein powder",
            "protein bar",
        ),
        "health",
    ),
    # Pets
    CategoryDefinition(
        "pets.pet-food",
        "Pet Food",
        (
            "pet food",
            "dog food",
            "cat food",
            "pet supply",
            "dog treats",
            "cat treats",
            "kibble",
            "aquarium",
        ),
        "pets",
    ),
    # Books, toys, custom
    CategoryDefinition(
        "custom.books",
        "Books",
        (
            "book",
            "books",
            "paperback",
            "hardcover",
            "kindle book",
            "novel",
            "textbook",
            "cookbook",
        ),
        "custom",
    ),
    CategoryDefinition(
        "custom.toys",
        "Toys",
        (
            "toy",
            "toys",
            "lego",
            "doll",
            "action figure",
            "plush",
            "puzzle",
            "board game",
        ),
        "custom",
    ),
)

# Brand → category (helps when product name contains brand but not category word)
_BRAND_CATEGORY_MAP: dict[str, str] = {
    "nike": "apparel.shoes",
    "adidas": "apparel.shoes",
    "puma": "apparel.shoes",
    "under armour": "apparel.shoes",
    "lululemon": "apparel.womens",
    "dyson": "home.appliance",
    "instant pot": "home.kitchen",
    "kitchenaid": "home.kitchen",
    "lego": "custom.toys",
    "nintendo": "gaming.console",
    "playstation": "gaming.console",
    "xbox": "gaming.console",
    "bose": "electronics.audio",
    "sony": "electronics.audio",
    "beats": "electronics.audio",
    "samsung": "electronics.tv",
    "lg": "electronics.tv",
    "tcl": "electronics.tv",
    "hisense": "electronics.tv",
    "apple": "electronics.phone",
    "dell": "electronics.laptop",
    "hp": "electronics.laptop",
    "lenovo": "electronics.laptop",
    "asus": "electronics.laptop",
    "dewalt": "tools.power",
    "makita": "tools.power",
}

# Attribute → category hints
_ATTRIBUTE_CATEGORY_MAP: dict[str, str] = {
    "oled": "electronics.tv",
    "qled": "electronics.tv",
    "mini-led": "electronics.tv",
    "4k": "electronics.tv",
    "8k": "electronics.tv",
    "120hz-plus": "electronics.tv",
    "smart-tv": "electronics.tv",
    "55-inch": "electronics.tv",
    "65-inch": "electronics.tv",
    "75-inch": "electronics.tv",
    "noise cancelling": "electronics.audio",
    "waterproof": "outdoors.camping",
    "wireless": "electronics.audio",
    "bluetooth": "electronics.audio",
    "refurbished": "electronics.laptop",
    "organic": "grocery.pantry",
}

# Precompute embeddings for each category definition for similarity scoring
_CATEGORY_EMBEDDINGS: dict[str, list[float]] = {}
for cd in _TAXONOMY_DEFS:
    doc = " ".join([cd.label] + list(cd.keywords) + [cd.slug.replace(".", " ")])
    _CATEGORY_EMBEDDINGS[cd.slug] = _embed(doc)


@dataclass(frozen=True)
class ClassificationResult:
    slug: str
    confidence: float
    reasoning: str
    matched_keywords: tuple[str, ...] = ()
    source: str = "heuristic"  # heuristic | brand | attribute | embedding | llm


class CategoryClassifier:
    """Agent-like analyzer for product titles."""

    def __init__(self, use_llm: bool = False):
        self.use_llm = use_llm

    def classify(
        self,
        product_name: str,
        description: str | None = None,
        declared_category: str | None = None,
        brand: str | None = None,
        attributes: Iterable[str] | None = None,
    ) -> ClassificationResult:
        """
        Classify product into taxonomy slug.

        Priority:
        1. LLM (if enabled and available)
        2. Declared category from page metadata (if matches taxonomy)
        3. Brand → category map
        4. Attribute → category map
        5. Keyword overlap scoring
        6. Embedding similarity
        7. Fallback to custom.* based on title noun
        """
        title = (product_name or "").strip()
        desc = (description or "").strip() if description else ""
        full_text = f"{title} {desc}".lower()
        full_text_spaced = f" {full_text} "

        # 1. LLM path (optional)
        if self.use_llm:
            llm_res = self._try_llm_classify(title, desc)
            if llm_res is not None:
                return llm_res

        # 2. Declared category from metadata, if it maps to known taxonomy
        if declared_category:
            decl = declared_category.strip()
            # Direct match to slug
            known_slugs = {cd.slug for cd in _TAXONOMY_DEFS}
            if decl.lower() in known_slugs:
                return ClassificationResult(
                    slug=decl.lower(),
                    confidence=0.92,
                    reasoning=f"Declared category '{decl}' directly matches taxonomy",
                    source="declared",
                )
            # Try keyword mapping inside declared category string
            for cd in _TAXONOMY_DEFS:
                for kw in cd.keywords:
                    if kw.lower() in decl.lower():
                        return ClassificationResult(
                            slug=cd.slug,
                            confidence=0.85,
                            reasoning=f"Declared category '{decl}' contains keyword '{kw}' → {cd.slug}",
                            matched_keywords=(kw,),
                            source="declared",
                        )

        # 3. Brand → category
        if brand:
            b_lower = brand.lower()
            if b_lower in _BRAND_CATEGORY_MAP:
                slug = _BRAND_CATEGORY_MAP[b_lower]
                # Only use if title doesn't contain stronger category signals
                # But brand is strong signal
                return ClassificationResult(
                    slug=slug,
                    confidence=0.78,
                    reasoning=f"Brand '{brand}' maps to category {slug}",
                    source="brand",
                )
            # Check brand substring in title
            for b_pattern, cat_slug in _BRAND_CATEGORY_MAP.items():
                if b_pattern.lower() in full_text:
                    return ClassificationResult(
                        slug=cat_slug,
                        confidence=0.72,
                        reasoning=f"Brand pattern '{b_pattern}' found in title → {cat_slug}",
                        matched_keywords=(b_pattern,),
                        source="brand",
                    )

        # 4. Attribute → category
        if attributes:
            for attr in attributes:
                a_lower = (attr or "").lower().strip()
                if a_lower in _ATTRIBUTE_CATEGORY_MAP:
                    return ClassificationResult(
                        slug=_ATTRIBUTE_CATEGORY_MAP[a_lower],
                        confidence=0.8,
                        reasoning=f"Attribute '{attr}' maps to {_ATTRIBUTE_CATEGORY_MAP[a_lower]}",
                        matched_keywords=(attr,),
                        source="attribute",
                    )

        # 5. Keyword overlap scoring + embedding similarity
        scores: dict[str, dict] = {}
        tokens = set(_tokenize(full_text))
        title_tokens = set(_tokenize(title))
        # Precompute title embedding
        title_emb = _embed(title + " " + desc[:200] if desc else title)

        for cd in _TAXONOMY_DEFS:
            kw_matches = []
            for kw in cd.keywords:
                # Multi-word keywords need spaced search
                if " " in kw:
                    if f" {kw.lower()} " in full_text_spaced or kw.lower() in full_text:
                        kw_matches.append(kw)
                else:
                    # Single word – use token set or spaced search for e.g., " tv "
                    if (
                        f" {kw.lower()} " in full_text_spaced
                        or kw.lower() in tokens
                        or kw.lower() in full_text
                    ):
                        # Avoid false positives for short keywords like "tv" inside "tvstand" – but spaced search helps
                        if len(kw) <= 3:
                            if (
                                f" {kw.lower()} " in full_text_spaced
                                or kw.lower() in title_tokens
                            ):
                                kw_matches.append(kw)
                        else:
                            kw_matches.append(kw)

            # Score: keyword count weighted, plus embedding similarity
            kw_score = 0.0
            for kw in kw_matches:
                # Longer keywords higher weight
                kw_score += 1.0 + (len(kw) * 0.1)
                # Boost if keyword appears in product name (not just description)
                if kw.lower() in title.lower():
                    kw_score += 0.5

            emb_sim = _cosine(title_emb, _CATEGORY_EMBEDDINGS[cd.slug])
            # Combine: kw_score is primary, emb_sim is secondary (0..1)
            # Normalize kw_score by keyword count expected
            combined = kw_score + (emb_sim * 2.0)

            scores[cd.slug] = {
                "kw_matches": kw_matches,
                "kw_score": kw_score,
                "emb_sim": emb_sim,
                "combined": combined,
                "definition": cd,
            }

        # Find best
        best_slug = max(scores, key=lambda k: scores[k]["combined"])
        best = scores[best_slug]

        if best["kw_score"] > 0:
            # We have at least one keyword match
            conf = (
                0.65
                + min(0.25, best["kw_score"] * 0.08)
                + min(0.15, max(0, best["emb_sim"]) * 0.15)
            )
            conf = min(0.92, conf)
            return ClassificationResult(
                slug=best_slug,
                confidence=conf,
                reasoning=f"Matched keywords {best['kw_matches']} with embedding sim {best['emb_sim']:.2f}",
                matched_keywords=tuple(best["kw_matches"]),
                source="heuristic",
            )

        # 6. If no keyword matches, try embedding similarity alone (threshold)
        # Sort by embedding similarity
        sorted_by_emb = sorted(
            _TAXONOMY_DEFS, key=lambda cd: scores[cd.slug]["emb_sim"], reverse=True
        )
        top_emb = sorted_by_emb[0]
        if scores[top_emb.slug]["emb_sim"] > 0.15:
            return ClassificationResult(
                slug=top_emb.slug,
                confidence=0.55 + scores[top_emb.slug]["emb_sim"] * 0.2,
                reasoning=f"No keywords, but embedding similarity {scores[top_emb.slug]['emb_sim']:.2f} to {top_emb.slug} ({top_emb.label})",
                source="embedding",
            )

        # 7. Fallback: custom category based on title last noun (allowlist)
        fallback = _fallback_custom_from_title(title)
        if fallback:
            return ClassificationResult(
                slug=fallback,
                confidence=0.45,
                reasoning=f"Fallback custom category from title '{title}' → {fallback}",
                source="fallback",
            )

        # Ultimate fallback
        return ClassificationResult(
            slug="electronics.tv",
            confidence=0.3,
            reasoning="No signals matched, default to electronics.tv",
            source="fallback",
        )

    def _try_llm_classify(
        self, title: str, description: str
    ) -> ClassificationResult | None:
        """Attempt Kimi/OpenAI-compatible LLM classification if API key present."""
        api_key = os.getenv("KIMI_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            return None

        # Check if stub mode disabled
        extraction_stub = os.getenv("EXTRACTION_STUB", "1").lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        if extraction_stub:
            # Respect stub flag – don't call external LLM in test mode unless overridden
            # Allow explicit override via LLM_CLASSIFIER_ENABLED
            if os.getenv("LLM_CLASSIFIER_ENABLED", "0").lower() not in {
                "1",
                "true",
                "yes",
                "on",
            }:
                return None

        # Build taxonomy list for prompt
        slug_list = ", ".join([f"{cd.slug} ({cd.label})" for cd in _TAXONOMY_DEFS])
        prompt = f"""You are Dealmate category classifier. Given product title and description, pick the single best category slug from this list:

{slug_list}

Product title: {title}
Description: {description[:500] if description else "N/A"}

Rules:
- Return JSON with keys: category (slug), confidence (0.0-1.0), reasoning (short)
- Only pick from provided list
- Prefer specific leaves like electronics.tv, apparel.shoes, grocery.pantry, health.supplement
- If unsure between similar, pick the one whose keywords overlap most

Example: "Nike Air Force 1 Men's Running Shoes" → {{"category":"apparel.shoes","confidence":0.92,"reasoning":"Brand Nike and shoe keywords match shoes"}}

Return JSON only.
"""

        try:
            # Try Kimi (Moonshot) compatible endpoint
            # Kimi docs: https://api.moonshot.cn/v1/chat/completions
            # We'll try configurable endpoint
            endpoint = os.getenv(
                "LLM_ENDPOINT", "https://api.moonshot.cn/v1/chat/completions"
            )
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            }
            body = {
                "model": os.getenv("LLM_MODEL", "moonshot-v1-8k"),
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a precise product categorization assistant. Return JSON only.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.1,
                "max_tokens": 200,
            }
            req = urllib.request.Request(
                endpoint, data=json.dumps(body).encode(), headers=headers, method="POST"
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                resp_data = json.loads(resp.read().decode())
                content = (
                    resp_data.get("choices", [{}])[0]
                    .get("message", {})
                    .get("content", "")
                )
                # Extract JSON from content
                json_match = re.search(r"\{.*\}", content, re.S)
                if json_match:
                    parsed = json.loads(json_match.group(0))
                    cat = parsed.get("category", "").lower().strip()
                    conf = float(parsed.get("confidence", 0.7))
                    reasoning = parsed.get("reasoning", "LLM classification")
                    # Validate slug
                    known = {cd.slug for cd in _TAXONOMY_DEFS}
                    if cat in known:
                        return ClassificationResult(
                            slug=cat,
                            confidence=min(0.98, max(0.5, conf)),
                            reasoning=f"LLM: {reasoning}",
                            source="llm",
                        )
        except Exception as e:
            # Don't fail extraction on LLM error
            # print(f"LLM classify failed: {e}")
            pass
        return None


def ensure_brand_in_db(brand_label: str) -> str | None:
    """
    Ensure brand exists in DB, creating it if needed.

    Uses independent session to avoid PendingRollbackError affecting
    the main deal transaction. Returns slug or None if creation fails.
    """
    try:
        import re

        from features.deals.backend.models import Brand

        slug = re.sub(r"[^a-z0-9]+", "-", brand_label.lower()).strip("-")
        if not slug:
            return None

        # Try separate session for creation to isolate failures
        try:
            from backend.app.db.session import get_sessionmaker

            Session = get_sessionmaker()
            tmp = Session()
            existing = tmp.get(Brand, slug)
            if existing is None:
                with tmp.begin_nested():
                    tmp.add(
                        Brand(slug=slug, label=brand_label.strip()[:80], enabled=True)
                    )
                    tmp.flush()
                tmp.commit()
            tmp.close()
        except Exception:
            # Creation via temp session may fail, but main path can still try
            try:
                tmp.rollback()
            except Exception:
                pass
            try:
                tmp.close()
            except Exception:
                pass

        return slug
    except Exception:
        return None


def _fallback_custom_from_title(title: str) -> str | None:
    """Fallback custom category from title last noun, with allowlist (from service.py logic)."""
    if not title:
        return None
    _GENERIC_STOPWORDS = frozenset(
        {
            "100",
            "30",
            "60",
            "90",
            "amazon",
            "and",
            "best",
            "bottle",
            "capsules",
            "chewables",
            "count",
            "ct",
            "deal",
            "for",
            "free",
            "gummies",
            "iu",
            "limited",
            "made",
            "mcg",
            "mg",
            "natural",
            "nature",
            "new",
            "organic",
            "oz",
            "pack",
            "prime",
            "sale",
            "shipping",
            "softgels",
            "tablets",
            "target",
            "the",
            "time",
            "top",
            "walmart",
            "with",
        }
    )
    _ALLOWED_FALLBACK_NOUNS = frozenset(
        {
            "book",
            "books",
            "toy",
            "toys",
            "shoe",
            "shoes",
            "legging",
            "leggings",
            "pants",
            "jacket",
            "hoodie",
            "jeans",
            "glasses",
            "watch",
            "bag",
            "luggage",
            "tent",
            "chair",
            "table",
            "sofa",
            "mattress",
            "pillow",
            "blanket",
            "coffee",
            "tea",
            "chocolate",
            "honey",
            "oil",
            "powder",
            "protein",
            "vitamin",
            "multivitamin",
            "supplement",
            "probiotic",
            "collagen",
            "shampoo",
            "soap",
            "lotion",
            "cream",
            "serum",
            "food",
            "treats",
            "kibble",
        }
    )
    words = re.findall(r"[a-zA-Z]{3,}", title)
    if not words:
        return None
    lowered = [w.lower() for w in words]
    filtered = [w for w in lowered if w not in _GENERIC_STOPWORDS]
    if not filtered:
        return None
    last = filtered[-1]
    if last not in _ALLOWED_FALLBACK_NOUNS:
        if len(filtered) >= 2 and filtered[-1] in _ALLOWED_FALLBACK_NOUNS:
            return f"custom.{last}"
        if any(w in filtered for w in ("multivitamin", "vitamin", "supplement")):
            return "health.supplement"
        return None
    return f"custom.{last}" if "." not in last else last


# Convenience singleton
_default_classifier = CategoryClassifier()


def classify_category(
    product_name: str,
    description: str | None = None,
    declared_category: str | None = None,
    brand: str | None = None,
    attributes: Iterable[str] | None = None,
    use_llm: bool = False,
) -> ClassificationResult:
    classifier = CategoryClassifier(use_llm=use_llm)
    return classifier.classify(
        product_name, description, declared_category, brand, attributes
    )


def enhanced_attribute_extraction(
    title: str,
    description: str | None = None,
    structured_attrs: Iterable[str] | None = None,
) -> list[str]:
    """
    Enhanced attribute extraction:
    - Preserves structured attributes
    - Extracts discoverable phrases
    - Extracts sizes, colors, materials, capacities, etc.
    Returns list of normalized attribute slugs/names, max 20.
    """
    found: list[str] = []
    for attr in structured_attrs or []:
        if isinstance(attr, str) and attr:
            cleaned = attr.strip().lower()
            if cleaned not in found:
                found.append(cleaned)

    text = f"{title} {description or ''}".lower()

    # Discoverable base
    _BASE_PHRASES = (
        "noise cancelling",
        "waterproof",
        "rechargeable",
        "eco friendly",
        "organic",
        "hardcover",
        "paperback",
        "stainless steel",
        "energy efficient",
        "wireless",
        "bluetooth",
        "water resistant",
        "quick dry",
        "breathable",
        "lightweight",
    )
    for phrase in _BASE_PHRASES:
        if phrase in text and phrase not in found:
            norm = (
                phrase.replace(" ", "-")
                if phrase in ("eco friendly", "stainless steel")
                else phrase
            )
            if norm not in found:
                found.append(norm)

    # Inches
    for m in re.finditer(
        r"\b(\d{2,3})\s*(?:-|\s)?inch(?:es)?\b|\b(\d{2,3})[\"”]", text
    ):
        size = m.group(1) or m.group(2)
        if size:
            val = f"{size}-inch"
            if val not in found:
                found.append(val)

    # Storage capacities: 128GB, 256GB, 1TB etc.
    for m in re.finditer(r"\b(\d+)\s*(gb|tb)\b", text):
        cap = f"{m.group(1)}{m.group(2)}"
        if cap not in found:
            found.append(cap)

    # RAM sizes
    for m in re.finditer(r"\b(\d+)\s*gb\s*ram\b", text):
        ram = f"{m.group(1)}gb-ram"
        if ram not in found:
            found.append(ram)

    # Screen resolution: 1080p, 4k, 8k, etc.
    for m in re.finditer(r"\b(4k|8k|1080p|1440p|2160p)\b", text):
        res = m.group(1)
        if res not in found:
            found.append(res)

    # Refresh rate
    for m in re.finditer(r"\b(60|120|144|240)hz\b", text):
        hz = f"{m.group(1)}hz"
        if hz not in found and f"{m.group(1)}hz-plus" not in found:
            # Map high refresh to 120hz-plus for taxonomy
            if int(m.group(1)) >= 120:
                if "120hz-plus" not in found:
                    found.append("120hz-plus")
            else:
                found.append(hz)

    # Colors
    _COLORS = (
        "black",
        "white",
        "red",
        "blue",
        "green",
        "silver",
        "gold",
        "gray",
        "grey",
        "pink",
        "purple",
        "brown",
        "beige",
        "yellow",
        "orange",
        "navy",
        "charcoal",
        "cream",
        "burgundy",
    )
    for color in _COLORS:
        if re.search(rf"\b{re.escape(color)}\b", text):
            if color not in found:
                found.append(color)

    # Materials
    _MATERIALS = (
        "cotton",
        "leather",
        "wool",
        "polyester",
        "nylon",
        "silk",
        "aluminum",
        "aluminium",
        "plastic",
        "rubber",
        "glass",
        "wood",
        "metal",
        "steel",
    )
    for mat in _MATERIALS:
        if re.search(rf"\b{re.escape(mat)}\b", text):
            if mat not in found:
                found.append(mat)

    # Apparel sizes: XS, XL, XXL, etc. – single letters S/M/L are too ambiguous (e.g., "Men's")
    # Only detect when explicit size context or multi-char sizes
    for m in re.finditer(r"\b(xxs|xs|xl|xxl|xxxl)\b", text):
        size = m.group(1).lower()
        if any(
            w in text
            for w in (
                "shirt",
                "pants",
                "jacket",
                "hoodie",
                "dress",
                "shoes",
                "size",
                "mens",
                "womens",
            )
        ):
            if size not in found:
                found.append(size)
    # Single letter sizes only when phrase like "size M" or "size L, ..." etc.
    for m in re.finditer(r"size\s*(xs|s|m|l|xl|xxl|xxxl)\b", text):
        size = m.group(1).lower()
        if size not in found:
            found.append(size)

    # Deduplicate and limit
    unique = []
    for item in found:
        if item not in unique:
            unique.append(item)
    return unique[:20]


def enhanced_brand_extraction(
    title: str, description: str | None = None, brand_from_meta: str | None = None
) -> str | None:
    """Extract brand from title if not in metadata, using known brand list."""
    if brand_from_meta:
        return brand_from_meta

    text = f"{title} {description or ''}".lower()
    # Check known brands list
    for b in _TAX_BRANDS:
        # Brand label and slug
        label = b.label.lower()
        slug = b.slug.lower()
        if label in text or slug in text:
            return b.label  # Return display label

    # Check expanded brand map keys
    for brand_key in _BRAND_CATEGORY_MAP.keys():
        if brand_key.lower() in text:
            return brand_key.title()

    # Try first word capitalization heuristic for unknown brand – first token if capitalized in original title?
    # Example: "Sony WH-1000XM5" -> brand Sony
    m = re.match(r"^([A-Z][a-z]+)", title)
    if m:
        candidate = m.group(1)
        if len(candidate) >= 3 and candidate.lower() not in _STOPWORDS:
            # Avoid generic words
            if candidate.lower() not in (
                "wireless",
                "bluetooth",
                "smart",
                "ultra",
                "pro",
            ):
                return candidate

    return None
