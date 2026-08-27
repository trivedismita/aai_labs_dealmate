"""Taxonomy seed — API spec §3.4.

The shared vocabulary every surface validates against: Smita's profile chips,
Katherine's filter chips, the extraction prompt's constrained output, and the
alert parser. Served by `GET /v1/taxonomy` and `GET /v1/merchants` so no client
hardcodes an enum.

Versioning rule (§3.4): adding a value is additive and does not bump
`schema_version`. Removing or renaming one does, and needs agreement from the
schema owner plus Smita and Katherine.

Two seeds here are placeholders and are called out as such below: BRANDS and
MERCHANT_ALLOWLIST. Both are superseded by inputs the team owes (§10).
"""

from __future__ import annotations

from typing import NamedTuple

TAXONOMY_VERSION = 1


class CategorySeed(NamedTuple):
    slug: str
    label: str
    parent_slug: str | None
    sort_order: int


class AttributeSeed(NamedTuple):
    slug: str
    label: str
    group_name: str


class BrandSeed(NamedTuple):
    slug: str
    label: str


class MerchantSeed(NamedTuple):
    id: str
    name: str
    domain: str
    url_patterns: list[str]
    trust_tier: str


# --------------------------------------------------------------------------- #
# Categories — two levels, exactly the §3.4 leaf list plus its implied parents.
#
# NOTE for review: §3.4 says "8 top-level, ~30 leaves" but enumerates 22 leaves
# across 11 top-level parents. The enumerated list is authoritative here; the
# counts in the prose need correcting or the list needs extending (Team, Day 3).
# --------------------------------------------------------------------------- #

_TOP_LEVEL = [
    # Top-level only — aligned with Slickdeals featured categories reference (https://slickdeals.net/deal-categories/)
    # Slugs kept stable for backward compat; labels made Slickdeals-like for UX.
    (
        "electronics",
        "Tech & Electronics",
    ),  # Slickdeals: Tech & Electronics, TV — covers laptop, tv, audio etc.
    ("home", "Home & Home Improvement"),
    ("apparel", "Clothing & Accessories"),
    ("gaming", "Video Games"),
    ("outdoors", "Sporting Goods"),  # Slickdeals: Sporting Goods → Outdoors
    ("baby", "Babies & Kids"),
    ("grocery", "Grocery"),
    ("beauty", "Health & Beauty"),
    ("tools", "Tools"),
    ("auto", "Autos"),
    ("travel", "Travel & Vacations"),
    ("pets", "Pets"),  # Slickdeals: Pets — pet food lives under here
    ("health", "Health"),  # supplemental, distinct from beauty for supplements
    ("books", "Books & Magazines"),
    ("toys", "Toys"),
    # Terminal, and deliberately last. "We could not tell" is a real answer and
    # needs somewhere to live: without it the classifier's no-signal path has to
    # name some real category, and whichever one it names silently absorbs every
    # unclassifiable deal. That was `electronics.tv`.
    ("uncategorized", "Uncategorized"),
]

_LEAVES = [
    ("electronics.tv", "TV"),
    ("electronics.monitor", "Monitor"),
    ("electronics.laptop", "Laptop"),
    ("electronics.audio", "Audio"),
    ("electronics.phone", "Phone"),
    ("electronics.wearable", "Wearable"),
    ("home.kitchen", "Kitchen"),
    ("home.furniture", "Furniture"),
    ("home.appliance", "Appliance"),
    ("apparel.mens", "Men's"),
    ("apparel.womens", "Women's"),
    ("apparel.shoes", "Shoes"),
    ("gaming.console", "Console"),
    ("gaming.pc", "PC"),
    ("gaming.games", "Games"),
    ("outdoors.fitness", "Fitness"),
    ("outdoors.camping", "Camping"),
    ("baby.gear", "Baby gear"),
    ("grocery.pantry", "Pantry"),
    ("beauty.skincare", "Skincare"),
    ("tools.power", "Power tools"),
    ("auto.parts", "Auto parts"),
    ("travel.luggage", "Luggage"),
    # Leaves the classifier already emits but the seed never had. Until these
    # existed, ingestion's FK guard dropped `books`/`toys`/`tablet` deals
    # outright and flattened supplements and pet food to their parents.
    ("electronics.tablet", "Tablet"),
    ("electronics.accessory", "Accessory"),
    ("home.cleaning", "Cleaning"),
    ("home.office", "Office & School"),
    ("health.supplement", "Supplement"),
    ("pets.pet-food", "Pet Food"),
    ("books.general", "Books"),
    ("toys.general", "Toys"),
]

#: Assigned when no signal supports any real category. Terminal, so it is a
#: valid `deals.category_slug`, but it is not a claim about the product.
UNCATEGORIZED_SLUG = "uncategorized"

CATEGORIES: list[CategorySeed] = [
    CategorySeed(slug, label, None, index)
    for index, (slug, label) in enumerate(_TOP_LEVEL)
] + [
    CategorySeed(slug, label, slug.split(".", 1)[0], index)
    for index, (slug, label) in enumerate(_LEAVES)
]

#: Only leaves are assignable to a deal (`deals.category_slug`, app-enforced).
#: `uncategorized` is terminal despite having no parent, so it belongs here too.
LEAF_CATEGORY_SLUGS = frozenset([slug for slug, _ in _LEAVES] + [UNCATEGORIZED_SLUG])
CATEGORY_SLUGS = frozenset(category.slug for category in CATEGORIES)


# --------------------------------------------------------------------------- #
# Attributes — enum-backed but grouped so the UI can offer typeahead.
# --------------------------------------------------------------------------- #

ATTRIBUTES: list[AttributeSeed] = [
    # Display / TV
    AttributeSeed("55-inch", '55"', "size"),
    AttributeSeed("65-inch", '65"', "size"),
    AttributeSeed("75-inch", '75"', "size"),
    AttributeSeed("20-inch", '20"', "size"),
    AttributeSeed("oled", "OLED", "panel"),
    AttributeSeed("qled", "QLED", "panel"),
    AttributeSeed("mini-led", "Mini-LED", "panel"),
    AttributeSeed("4k", "4K", "resolution"),
    AttributeSeed("8k", "8K", "resolution"),
    AttributeSeed("120hz-plus", "120Hz+", "refresh"),
    # Connectivity / power
    AttributeSeed("wireless", "Wireless", "connectivity"),
    AttributeSeed("bluetooth", "Bluetooth", "connectivity"),
    AttributeSeed("wifi-6", "Wi-Fi 6", "connectivity"),
    AttributeSeed("cordless", "Cordless", "power"),
    # Condition / form
    AttributeSeed("refurbished", "Refurbished", "condition"),
    AttributeSeed("open-box", "Open box", "condition"),
    AttributeSeed("portable", "Portable", "form"),
    AttributeSeed("lightweight", "Lightweight", "form"),
    AttributeSeed("stackable", "Stackable", "form"),
    AttributeSeed("smart-tv", "Smart TV", "feature"),
    # Material / color — relevant for apparel/home, NOT pets
    AttributeSeed("stainless-steel", "Stainless Steel", "material"),
    AttributeSeed("steel", "Steel", "material"),
    AttributeSeed("leather", "Leather", "material"),
    AttributeSeed("black", "Black", "color"),
    # Pet / grocery / health / beauty — accurate domain attrs
    AttributeSeed("organic", "Organic", "dietary"),
    AttributeSeed("grain-free", "Grain Free", "dietary"),
    AttributeSeed("high-protein", "High Protein", "dietary"),
    AttributeSeed("natural", "Natural", "dietary"),
    AttributeSeed("gluten-free", "Gluten Free", "dietary"),
    AttributeSeed("hypoallergenic", "Hypoallergenic", "health"),
    AttributeSeed("fragrance-free", "Fragrance Free", "health"),
    AttributeSeed("waterproof", "Waterproof", "feature"),
    AttributeSeed("cotton", "Cotton", "material"),
    # Activity attributes — additive per §3.4, needed for "adidas running shoes" example.
    AttributeSeed("running", "Running", "activity"),
]

ATTRIBUTE_SLUGS = frozenset(attribute.slug for attribute in ATTRIBUTES)
MAX_ATTRIBUTES_PER_DEAL = 20


# --------------------------------------------------------------------------- #
# Brands — PLACEHOLDER.
#
# §3.4 defines the brand field as enum-backed but seeds no list. This starter set
# exists so `deals.brand_slug` (FK RESTRICT) is usable in development. It is not
# a product decision: pending the Day-3 taxonomy review (§10, "Team").
# --------------------------------------------------------------------------- #

BRANDS: list[BrandSeed] = [
    BrandSeed(slug, label)
    for slug, label in [
        ("apple", "Apple"),
        ("samsung", "Samsung"),
        ("lg", "LG"),
        ("sony", "Sony"),
        ("tcl", "TCL"),
        ("hisense", "Hisense"),
        ("dell", "Dell"),
        ("hp", "HP"),
        ("lenovo", "Lenovo"),
        ("asus", "ASUS"),
        ("bose", "Bose"),
        ("anker", "Anker"),
        ("logitech", "Logitech"),
        ("dyson", "Dyson"),
        ("instant-pot", "Instant Pot"),
        ("nintendo", "Nintendo"),
        ("microsoft", "Microsoft"),
        ("nike", "Nike"),
        ("adidas", "Adidas"),
        ("dewalt", "DeWalt"),
    ]
]

BRAND_SLUGS = frozenset(brand.slug for brand in BRANDS)


# --------------------------------------------------------------------------- #
# Merchants — PLACEHOLDER.
#
# The real allowlist is Madhuri's JSON (§3.4 shape, owed Day 2, blocks URL
# validation and the merchant enum). This seed keeps submit and RSS ingestion
# runnable in development and is replaced wholesale when the JSON lands:
# same shape, loaded into the `merchants` table by the same seed path.
#
# Patterns use `[.]` rather than `\.` — deliberately, not stylistically. These
# strings round-trip through JSONB literals in generated SQL, where SQLAlchemy's
# Postgres dialect doubles backslashes on the assumption that
# `standard_conforming_strings` is off. On a modern server it is on, so a `\.`
# here would silently become `\\.` in the database and stop matching. A regex
# with no backslashes cannot be corrupted by an escaping layer.
# --------------------------------------------------------------------------- #

MERCHANT_ALLOWLIST_VERSION = 1

MERCHANTS: list[MerchantSeed] = [
    MerchantSeed(
        "amazon",
        "Amazon",
        "amazon.com",
        ["^https://(www[.])?amazon[.]com/.+"],
        "verified",
    ),
    MerchantSeed(
        "bestbuy",
        "Best Buy",
        "bestbuy.com",
        ["^https://(www[.])?bestbuy[.]com/.+"],
        "verified",
    ),
    MerchantSeed(
        "walmart",
        "Walmart",
        "walmart.com",
        ["^https://(www[.])?walmart[.]com/.+"],
        "verified",
    ),
    MerchantSeed(
        "target",
        "Target",
        "target.com",
        ["^https://(www[.])?target[.]com/.+"],
        "verified",
    ),
    MerchantSeed(
        "newegg", "Newegg", "newegg.com", ["^https://(www[.])?newegg[.]com/.+"], "known"
    ),
    MerchantSeed(
        "bhphotovideo",
        "B&H Photo Video",
        "bhphotovideo.com",
        ["^https://(www[.])?bhphotovideo[.]com/.+"],
        "known",
    ),
    MerchantSeed(
        "costco",
        "Costco",
        "costco.com",
        ["^https://(www[.])?costco[.]com/.+"],
        "verified",
    ),
    MerchantSeed(
        "homedepot",
        "The Home Depot",
        "homedepot.com",
        ["^https://(www[.])?homedepot[.]com/.+"],
        "verified",
    ),
]

MERCHANT_IDS = frozenset(merchant.id for merchant in MERCHANTS)


# --------------------------------------------------------------------------- #
# Currency — §3.4 / §11 Q6. MVP validates USD only and rejects everything else
# with UNSUPPORTED_CURRENCY rather than silently converting.
# --------------------------------------------------------------------------- #

SUPPORTED_CURRENCIES = frozenset({"USD"})
DEFAULT_CURRENCY = "USD"

#: Cannot be published without explicit user confirmation (§3.7).
CRITICAL_FIELDS = ("merchant.id", "price.current", "price.currency")

#: Every field the correction UI may edit (§8.2 — "all editable").
EDITABLE_FIELDS = (
    "title",
    "description",
    "brand",
    "model",
    "category",
    "attributes",
    "merchant.id",
    "price.current",
    "price.currency",
    "price.list",
    "price.shipping",
    "price.coupon_code",
    "availability",
    "expires_at",
    "image_source_url",
)
