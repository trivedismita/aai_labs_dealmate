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
    from features.deals.backend.taxonomy import UNCATEGORIZED_SLUG
except Exception:
    _TAX_CATEGORIES = []
    _TAX_BRANDS = []
    UNCATEGORIZED_SLUG = "uncategorized"

#: Below this, a result carries no usable claim and a caller's own prior (e.g.
#: the per-feed category hint) should win. Both the embedding path and the
#: no-signal path stay under it by construction.
LOW_CONFIDENCE = 0.55

#: Cosine floor for accepting an embedding-only match. `_embed` hashes tokens
#: into 384 signed buckets, so unrelated text collides by chance; 0.15 sat
#: inside that noise floor.
EMBEDDING_MIN_SIMILARITY = 0.40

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
            "projector",
            "home theater",
        ),
        "electronics",
    ),
    CategoryDefinition(
        "electronics.laptop",
        "Laptop",
        (
            "laptop",
            # Not bare "notebook": a Mead 5-Subject Notebook is stationery, and
            # deal feeds carry far more paper notebooks than notebook PCs.
            "notebook computer",
            "notebook pc",
            "macbook",
            # Model families. Without these "ASUS Zenbook 14 OLED" matched only
            # "oled" and classified as a television.
            "zenbook",
            "vivobook",
            "ideapad",
            "thinkbook",
            "inspiron",
            "latitude",
            "pavilion",
            "aspire",
            "spectre",
            "omen",
            "legion",
            "chromebook",
            "ultrabook",
            "thinkpad",
            "xps",
            "surface laptop",
            "gaming laptop",
            "business laptop",
            # Networking gear used to be listed here *and* under gaming.pc,
            # which made every router an exact keyword tie between the two.
            # The winner then came down to embedding noise, so adding an
            # unrelated laptop keyword could silently flip it. It lives in
            # electronics.accessory now, which is also just more accurate.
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
        "electronics.monitor",
        "Monitor",
        (
            "monitor",
            "gaming monitor",
            "computer monitor",
            "display",
            "ips monitor",
            "qhd monitor",
            "4k monitor",
            "curved monitor",
            "ultrawide monitor",
            '27" monitor',
            '32" monitor',
            "dell monitor",
            "lg monitor",
            "samsung monitor",
            "computer display",
            "computer screen",
        ),
        "electronics",
    ),
    CategoryDefinition(
        "electronics.accessory",
        "Accessory",
        (
            "printer",
            "label maker",
            "label printer",
            "stylus",
            "dash cam",
            "dashcam",
            "webcam",
            "charger",
            "power bank",
            "usb cable",
            "hdmi cable",
            "battery",
            "batteries",
            "surge protector",
            "docking station",
            "hard drive",
            "ssd",
            "flash drive",
            "memory card",
            "sd card",
            # Networking, moved off electronics.laptop/gaming.pc — see the note
            # on electronics.laptop.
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
        "electronics.tablet",
        "Tablet",
        (
            # Not bare "tablet": supplements are sold by the tablet, and
            # "Iron 65mg 100 Tablets" is not an iPad. Device senses only.
            "ipad",
            "galaxy tab",
            "android tablet",
            "fire tablet",
            "tablet computer",
            "tablet pc",
        ),
        "electronics",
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
            "steam cleaner",
            "steamer",
            "vacuum cleaner",
            "space heater",
            # Not bare "iron": it is also a supplement ("Iron 65mg") and a golf
            # club ("Golf Iron Set").
            "steam iron",
            "clothes iron",
        ),
        "home",
    ),
    CategoryDefinition(
        "home.office",
        "Office & School",
        (
            "notebook",
            "composition notebook",
            "pen",
            "pens",
            "gel pen",
            "marker",
            "markers",
            "sharpie",
            "pencil",
            "highlighter",
            "binder",
            "folder",
            "sticky notes",
            "post-it",
            "copy paper",
            "printer paper",
            "planner",
            "stapler",
            "scissors",
            "index cards",
            "school supplies",
        ),
        "home",
    ),
    CategoryDefinition(
        "home.cleaning",
        "Cleaning",
        (
            "dish soap",
            "detergent",
            "laundry detergent",
            "fabric softener",
            "bleach",
            "disinfecting wipes",
            "disinfectant",
            "cleaning spray",
            "all purpose cleaner",
            "paper towel",
            "paper towels",
            "toilet paper",
            "trash bag",
            "trash bags",
            # Not bare "sponge": makeup sponges are beauty.
            "cleaning sponge",
            "scrub sponge",
            "mop",
            "broom",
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
            # Longer than the bare "monitor" in electronics.accessory, so it
            # outscores it — a baby monitor is nursery gear, not a display.
            "baby monitor",
            "baby wipes",
            "crib",
            "bassinet",
            "high chair",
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
            "vinegar",
            "cider",
            "juice",
            "sauce",
            "cereal",
            "pasta",
            "rice",
            "flour",
            "sugar",
            # Not bare "spice": Old Spice is a deodorant brand.
            "seasoning",
            "soda",
            "sparkling water",
            "granola",
            "oatmeal",
            "candy",
            # Candy gummy forms only. "gummy" singular reaches "Gummy Bears"
            # and "Gummy Clusters" but NOT "Gummies", because the plural rule
            # appends s/es to the needle and "gummys" is not "gummies" — which
            # leaves bare "gummies" free to mean the supplement. Beet Root and
            # Biotin Gummies are supplements and were being pulled to grocery.
            "gummy",
            "gummy bears",
            "gummy clusters",
            "gummy candy",
            "sour gummies",
            "popcorn",
            "chips",
            "crackers",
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
            # Compound forms that used to be caught only because matching was
            # unanchored — "driver" reached inside "screwdriver". Now that
            # matching is whole-word these have to be named.
            "screwdriver",
            "nut driver",
            "bit set",
            "socket",
            "socket set",
            "wrench",
            # Not bare "ratchet": ratchet *belts* are menswear.
            "ratchet wrench",
            "pliers",
            # Not bare "hammer": Arm & Hammer is a laundry and baking-soda
            # brand and shows up constantly in deal feeds.
            "claw hammer",
            "sledgehammer",
            "duct tape",
            "tape measure",
            "hose",
            "hose reel",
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
            # Dosage forms. These are what a supplement listing actually says,
            # and without them "Iron 65mg 100 Tablets" had no supplement
            # evidence at all to outweigh a device keyword.
            "softgel",
            "softgels",
            "capsule",
            "capsules",
            "gummies",
            "gummy vitamins",
            "chewables",
            # Actives that appear without the word "vitamin" anywhere in the
            # title, e.g. "Beet Root Gummies", "VitaUp Biotin Gummies".
            "biotin",
            "beet root",
            "ashwagandha",
            "turmeric",
            "elderberry",
            "melatonin",
            "glucosamine",
            "electrolyte",
            "mcg",
            "mg",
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
    # Books, toys
    CategoryDefinition(
        "books.general",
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
        "books",
    ),
    CategoryDefinition(
        "toys.general",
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
        "toys",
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

#: Typographic characters RSS feeds emit that ASCII keyword lists do not have.
#: hip2save and Slickdeals both publish curly apostrophes, so "Men’s Hawaiian
#: Shirts" never matched the "men's" keyword and fell through to the default.
_PUNCTUATION_FOLD = str.maketrans(
    {
        "‘": "'",  # ‘
        "’": "'",  # ’
        "‚": "'",
        "“": '"',  # “
        "”": '"',  # ”
        "–": "-",  # en dash
        "—": "-",  # em dash
        "−": "-",  # minus
        " ": " ",  # nbsp
    }
)


#: Dosage and weight units written flush against their number ("65mg"). The
#: digit is a word character, so it blocks the opening boundary in `_mentions`
#: and "mg" never matched. Split only this closed list of units — a blanket
#: digit/letter split would also break "4k" and "8k", which are real keywords.
_ATTACHED_UNIT_RE = re.compile(r"(\d)\s*(mg|mcg|iu|ct|oz|ml|lb|kg)(?![a-z0-9])")


def _fold(text: str) -> str:
    """Lowercase, fold typographic punctuation, and detach dosage units."""
    folded = (text or "").translate(_PUNCTUATION_FOLD).lower()
    return _ATTACHED_UNIT_RE.sub(r"\1 \2", folded)


def _mentions(needle: str, text: str) -> bool:
    """Whole-word containment.

    `needle in text` is wrong for brand names and short keywords alike: "lg"
    hits Colgate, Folgers and Elgin; "hp" hits toothpaste; "apple" hits
    pineapple and applesauce. Each of those routed a grocery or beauty deal
    into electronics. Multi-word needles are matched as a phrase, with the
    boundary applied at each end.

    A trailing plural is allowed so "book" still matches "books" — the closing
    boundary keeps that from re-opening the substring hole, since "pan" gains
    "pans" but still cannot reach "pants".

    A trailing model number is allowed too, because product names run straight
    into them: "galaxy s" has to reach "Galaxy S24", or a Samsung phone finds
    no keyword at all and falls through to the brand map, which maps samsung to
    electronics.tv.
    """
    if not needle or not text:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(needle)}(?:e?s)?\d*(?![a-z0-9])"
    return re.search(pattern, text) is not None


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
        3. Keyword overlap scoring
        4. Brand → category map
        5. Attribute → category map
        6. Embedding similarity
        7. Fallback from title noun
        8. `uncategorized`

        Keyword scoring outranks the brand and attribute maps. Those two ran
        first historically and it cost accuracy in both directions: a brand map
        entry that is also an ordinary word ("apple") hijacked food deals, and
        the attribute map sent anything tagged `wireless` or `4k` to a TV
        regardless of what the title said it was.
        """
        title = (product_name or "").strip()
        desc = (description or "").strip() if description else ""
        full_text = _fold(f"{title} {desc}")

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
                    if _mentions(kw.lower(), decl.lower()):
                        return ClassificationResult(
                            slug=cd.slug,
                            confidence=0.85,
                            reasoning=f"Declared category '{decl}' contains keyword '{kw}' → {cd.slug}",
                            matched_keywords=(kw,),
                            source="declared",
                        )

        # 3. Brand → category
        # 3. Keyword overlap scoring + embedding similarity
        scores: dict[str, dict] = {}
        # Precompute title embedding
        title_emb = _embed(title + " " + desc[:200] if desc else title)

        for cd in _TAXONOMY_DEFS:
            kw_matches = [kw for kw in cd.keywords if _mentions(kw.lower(), full_text)]

            # Score: keyword count weighted, plus embedding similarity
            kw_score = 0.0
            for kw in kw_matches:
                # Longer keywords higher weight
                kw_score += 1.0 + (len(kw) * 0.1)
                # Boost if keyword appears in product name (not just description)
                if _mentions(kw.lower(), title.lower()):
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

        # Find best. Rank on keyword score first and use the embedding only to
        # break ties among categories that actually matched something —
        # selecting on `combined` let a zero-keyword category outrank a real
        # keyword hit, fail the `kw_score > 0` gate below, and drop the whole
        # classification through to the no-signal path.
        #
        # The final `k` in the sort key is what stops ordering from being
        # load-bearing: `max()` and a stable `sorted()` both return the first
        # element on a tie, and the first element of `scores` is whatever
        # `_TAXONOMY_DEFS` happens to list first. That was `electronics.tv`, so
        # every all-zero tie resolved to a TV.
        best_slug = max(
            scores, key=lambda k: (scores[k]["kw_score"], scores[k]["emb_sim"], k)
        )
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

        # 4. Brand → category, consulted only now that the title's own product
        # nouns have been given first refusal.
        #
        # Brand is a weaker signal than an explicit noun, and several brand
        # names are also common words: whole-word matching stops "lg" hitting
        # Colgate, but it cannot help with "Bragg Organic Apple Cider Vinegar",
        # where Apple really is a standalone token. Letting "vinegar" win over
        # "apple" is what makes that deal grocery instead of a phone.
        if brand:
            b_lower = brand.lower()
            if b_lower in _BRAND_CATEGORY_MAP:
                slug = _BRAND_CATEGORY_MAP[b_lower]
                return ClassificationResult(
                    slug=slug,
                    confidence=0.78,
                    reasoning=f"Brand '{brand}' maps to category {slug}",
                    source="brand",
                )
            # Scanned longest-key-first so "instant pot" wins over a bare token
            # that happens to also appear.
            for b_pattern in sorted(_BRAND_CATEGORY_MAP, key=len, reverse=True):
                if _mentions(b_pattern.lower(), full_text):
                    cat_slug = _BRAND_CATEGORY_MAP[b_pattern]
                    return ClassificationResult(
                        slug=cat_slug,
                        confidence=0.72,
                        reasoning=f"Brand pattern '{b_pattern}' found in title → {cat_slug}",
                        matched_keywords=(b_pattern,),
                        source="brand",
                    )

        # 5. Attribute → category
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

        # 6. If no keyword matches, try embedding similarity alone.
        #
        # `_embed` is a hashed lexical embedder with random signs, so two
        # unrelated strings collide in a handful of the 384 dimensions purely
        # by chance. At the old 0.15 threshold that noise cleared the bar
        # routinely and was reported as a finding: "Comatose" scored auto.parts
        # and "Find My Frogs Bundle" scored baby.gear. This is a weak signal and
        # it is thresholded and scored as one.
        top_emb = max(
            _TAXONOMY_DEFS, key=lambda cd: (scores[cd.slug]["emb_sim"], cd.slug)
        )
        top_sim = scores[top_emb.slug]["emb_sim"]
        if top_sim > EMBEDDING_MIN_SIMILARITY:
            return ClassificationResult(
                slug=top_emb.slug,
                # Deliberately below LOW_CONFIDENCE so a caller holding a better
                # prior (the per-feed hint) can still override. The old formula
                # started at 0.55 and could only ever exceed it.
                confidence=min(0.5, 0.3 + top_sim * 0.4),
                reasoning=f"No keywords, but embedding similarity {top_sim:.2f} to {top_emb.slug} ({top_emb.label})",
                source="embedding",
            )

        # 7. Fallback: category from title last noun (allowlist)
        fallback = _fallback_custom_from_title(title)
        if fallback:
            return ClassificationResult(
                slug=fallback,
                confidence=0.45,
                reasoning=f"Fallback category from title '{title}' → {fallback}",
                source="fallback",
            )

        # 8. Nothing matched. Say so, rather than picking a real category —
        # naming one here is what made `electronics.tv` the silent home for
        # every duct tape, dish soap and untitled game bundle in the feed.
        return ClassificationResult(
            slug=UNCATEGORIZED_SLUG,
            confidence=0.0,
            reasoning="No signals matched",
            source="none",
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
    # Every allowed noun resolves to a seeded leaf. The old code returned
    # `custom.<noun>` for these, and `custom` is not a taxonomy parent — so
    # ingestion's FK guard discarded the deal outright rather than filing it.
    _NOUN_TO_SLUG = {
        "book": "books.general",
        "books": "books.general",
        "toy": "toys.general",
        "toys": "toys.general",
        "shoe": "apparel.shoes",
        "shoes": "apparel.shoes",
        "legging": "apparel.womens",
        "leggings": "apparel.womens",
        "pants": "apparel.mens",
        "jacket": "apparel.mens",
        "hoodie": "apparel.mens",
        "jeans": "apparel.mens",
        "glasses": "apparel.mens",
        "watch": "electronics.wearable",
        # "bag" is deliberately absent: a grocery bag, a tote and a suitcase
        # are three categories, and the last noun of a title cannot tell them
        # apart. It sent "Bulgur Wheat 5 lb Bag" to luggage.
        "luggage": "travel.luggage",
        "tent": "outdoors.camping",
        "chair": "home.furniture",
        "table": "home.furniture",
        "sofa": "home.furniture",
        "mattress": "home.furniture",
        "pillow": "home.furniture",
        "blanket": "home.furniture",
        "coffee": "grocery.pantry",
        "tea": "grocery.pantry",
        "chocolate": "grocery.pantry",
        "honey": "grocery.pantry",
        "oil": "grocery.pantry",
        "powder": "health.supplement",
        "protein": "health.supplement",
        "vitamin": "health.supplement",
        "multivitamin": "health.supplement",
        "supplement": "health.supplement",
        "probiotic": "health.supplement",
        "collagen": "health.supplement",
        "shampoo": "beauty.skincare",
        "soap": "beauty.skincare",
        "lotion": "beauty.skincare",
        "cream": "beauty.skincare",
        "serum": "beauty.skincare",
        "food": "pets.pet-food",
        "treats": "pets.pet-food",
        "kibble": "pets.pet-food",
    }
    words = re.findall(r"[a-zA-Z]{3,}", title)
    if not words:
        return None
    lowered = [w.lower() for w in words]
    filtered = [w for w in lowered if w not in _GENERIC_STOPWORDS]
    if not filtered:
        return None
    last = filtered[-1]
    if last in _NOUN_TO_SLUG:
        return _NOUN_TO_SLUG[last]
    if any(w in filtered for w in ("multivitamin", "vitamin", "supplement")):
        return "health.supplement"
    return None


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

    text = _fold(f"{title} {description or ''}")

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
    """Extract brand from title if not in metadata, using known brand list.

    Matching is whole-word. Substring matching here was the source of the worst
    misroutes in the pipeline, because a wrong brand becomes a wrong category
    one step later via `_BRAND_CATEGORY_MAP`: "Colgate" and "Folgers" both
    contain "lg" and so were read as LG, then filed as `electronics.tv`.
    """
    if brand_from_meta:
        return brand_from_meta

    text = _fold(f"{title} {description or ''}")
    # Check known brands list, longest label first so "Instant Pot" is not
    # pre-empted by a shorter brand that also appears.
    for b in sorted(_TAX_BRANDS, key=lambda s: len(s.label), reverse=True):
        if _mentions(b.label.lower(), text) or _mentions(b.slug.lower(), text):
            return b.label  # Return display label

    # Check expanded brand map keys
    for brand_key in sorted(_BRAND_CATEGORY_MAP, key=len, reverse=True):
        if _mentions(brand_key.lower(), text):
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
