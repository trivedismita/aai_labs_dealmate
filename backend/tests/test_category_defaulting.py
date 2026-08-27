"""Regression tests for the "everything is electronics" feed bug.

A live database held 1006 ingested deals, 79.3% of them under `electronics` —
651 on the bare parent and 118 on `electronics.tv`. Those two slugs were not
classifications, they were the two places the pipeline sent a deal when it had
nothing to say about it:

- `category_classifier.classify()` ended in a hardcoded `electronics.tv`.
- `normalize._category_from_envelope()` and `service._infer_category()` named
  slugs the taxonomy never seeded (`electronics.gaming`, `electronics.pc-parts`,
  `fashion`, `Books`), which ingestion's FK guard then flattened to the parent
  or dropped.
- Brand matching was unanchored substring containment, so "lg" hit Colgate and
  Folgers, "hp" hit toothpaste and "apple" hit applesauce — each one routed via
  `_BRAND_CATEGORY_MAP` into electronics.

The shared property these tests protect: **when the pipeline does not know, it
says `uncategorized`** — it never names a real category as a stand-in.
"""

from __future__ import annotations

import pytest

from features.deals.backend.category_classifier import (
    _TAXONOMY_DEFS,
    LOW_CONFIDENCE,
    classify_category,
    enhanced_brand_extraction,
)
from features.deals.backend.taxonomy import CATEGORY_SLUGS, UNCATEGORIZED_SLUG
from features.ingestion.backend.normalize import _category_from_envelope
from features.ingestion.backend.sources_config import (
    category_prior_for,
    load_sources,
)

# Real Slickdeals and IsThereAnyDeal titles with no product noun for the
# keyword matcher to catch. Every one of these previously became a TV.
NO_SIGNAL_TITLES = [
    "A.I.L.A + Comatose",
    "SCP The Beginning",
    "The Bueno Publisher Bundle",
    "There's Comatose Down There",
    "Walgreens Photo: Prints, Posters & Photo Enlargements 50% Off",
]


@pytest.mark.parametrize("title", NO_SIGNAL_TITLES)
def test_titles_with_no_signal_are_uncategorized_not_electronics(title):
    result = classify_category(title)
    assert result.slug == UNCATEGORIZED_SLUG
    assert result.confidence < LOW_CONFIDENCE


# A brand name hiding inside an unrelated word. The brand must not be inferred
# at all. (title, brand that must NOT be inferred, category it used to produce)
SUBSTRING_TRAPS = [
    ("Colgate Total Whitening Toothpaste", "LG", "electronics.tv"),
    ("Folgers Classic Roast Coffee", "LG", "electronics.tv"),
    ("Bulgur Wheat 5 lb Bag", "LG", "electronics.tv"),
    ("Elgin Wall Clock", "LG", "electronics.tv"),
    ("Crest 3D White Toothpaste 3 Pack", "HP", "electronics.laptop"),
    ("Mott's Applesauce Cups 12 Pack", "Apple", "electronics.phone"),
    ("Pineapple Chunks in Juice 20 oz", "Apple", "electronics.phone"),
]


@pytest.mark.parametrize("title,bad_brand,bad_category", SUBSTRING_TRAPS)
def test_brand_matching_is_whole_word(title, bad_brand, bad_category):
    """ "lg" is inside Colgate; "hp" is inside toothpaste. Neither is a brand."""
    brand = enhanced_brand_extraction(title)
    assert brand != bad_brand

    result = classify_category(title, brand=brand)
    assert result.slug != bad_category


# A brand name that is also an ordinary word, standing alone. Word boundaries
# cannot help here — "Apple" really is a token in "Apple Cider Vinegar" — so
# what protects these is keyword scoring running ahead of the brand map.
AMBIGUOUS_BRAND_WORDS = [
    ("Bragg Organic Apple Cider Vinegar 32 oz", "grocery.pantry"),
    ("Pineapple Chunks in Juice 20 oz", "grocery.pantry"),
]


@pytest.mark.parametrize("title,expected", AMBIGUOUS_BRAND_WORDS)
def test_product_nouns_outrank_a_brand_that_is_also_a_common_word(title, expected):
    brand = enhanced_brand_extraction(title)
    assert classify_category(title, brand=brand).slug == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        ("LG C4 65 inch OLED TV", "electronics.tv"),
        ("Apple iPhone 15 Pro 256GB", "electronics.phone"),
        ("Apple Watch Series 10 46mm", "electronics.wearable"),
    ],
)
def test_a_real_brand_mention_still_classifies(title, expected):
    """Neither the boundary fix nor the reordering may cost us genuine hits."""
    brand = enhanced_brand_extraction(title)
    assert classify_category(title, brand=brand).slug == expected


def test_plural_keywords_still_match():
    """Whole-word matching allows a trailing plural, so "book" finds "books"."""
    assert classify_category("Paperback Books Bundle").slug == "books.general"


def test_pants_does_not_match_the_pan_keyword():
    """...but the plural allowance must not reopen the substring hole."""
    result = classify_category("Dockers Men's Straight Fit Pants")
    assert not result.slug.startswith("home.kitchen")


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Men’s Hawaiian Shirts from $6.99 on Amazon", "apparel.mens"),
        ("Women’s Embroidered Halloween Sweatshirt $9.99", "apparel.womens"),
        ("Men's Hanes SuperSoft Boxer Briefs", "apparel.mens"),
    ],
)
def test_typographic_apostrophes_match_ascii_keywords(title, expected):
    """hip2save and Slickdeals publish curly apostrophes.

    The keyword list is ASCII, so "Men’s Hawaiian Shirts" missed the "men's"
    keyword entirely and defaulted. Both spellings must land the same way.
    """
    assert classify_category(title).slug == expected


# Words that name a tech product in one sense and something ordinary in
# another. Whole-word matching does not help — the word really is present — so
# each is either narrowed to its device sense or outscored by a longer keyword
# from the category that actually owns it.
POLYSEMOUS_KEYWORDS = [
    # "notebook" is stationery far more often than it is a laptop
    ("Mead Five Star 5-Subject Notebook 200 Pages", "home.office"),
    ("Composition Notebook 3-Pack Wide Ruled", "home.office"),
    ("Dell XPS 13 Notebook Computer", "electronics.laptop"),
    # "tablet" is a dosage form
    ("Nature's Bounty Iron 65mg 100 Tablets", "health.supplement"),
    ("Nature Made Vitamin D3 300 Tablets", "health.supplement"),
    ("Amazon Fire HD 10 Tablet", "electronics.tablet"),
    ("Apple iPad Air 11-inch 128GB", "electronics.tablet"),
    # "iron" is a supplement and a golf club as well as an appliance
    ("Rowenta Steam Iron for Clothes", "home.appliance"),
    # "monitor" is nursery equipment as well as a display
    ("Infant Optics Baby Monitor DXR-8", "baby.gear"),
    ('Samsung 27" Curved Gaming Monitor', "electronics.monitor"),
]


@pytest.mark.parametrize("title,expected", POLYSEMOUS_KEYWORDS)
def test_polysemous_keywords_resolve_to_the_right_sense(title, expected):
    assert classify_category(title).slug == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Nature's Bounty Iron 65mg 100 Tablets", "health.supplement"),
        ("Zinc 50mg 250 Tablets", "health.supplement"),
        ("Vitamin B12 1000mcg Softgels", "health.supplement"),
    ],
)
def test_dosage_units_attached_to_their_number_still_match(title, expected):
    """ "65mg" is one token, so the digit blocked the boundary before "mg" and
    the supplement had no evidence of being one."""
    assert classify_category(title).slug == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        ('Samsung 65" 4K QLED Smart TV', "electronics.tv"),
        ('Hisense 75" 8K Mini-LED TV', "electronics.tv"),
        ("TP-Link AC1300 USB WiFi Adapter", "electronics.accessory"),
    ],
)
def test_detaching_dosage_units_does_not_split_real_keywords(title, expected):
    """The unit split is a closed list precisely so "4k", "8k" and "ac1300"
    survive it."""
    assert classify_category(title).slug == expected


def test_every_classifier_output_is_a_seeded_slug():
    """Ingestion drops any category the taxonomy does not seed.

    `custom.books`, `custom.toys` and `custom.tablet` used to fail this: there
    is no `custom` parent, so those deals were discarded at ingest rather than
    filed.
    """
    for definition in _TAXONOMY_DEFS:
        assert definition.slug in CATEGORY_SLUGS, (
            f"{definition.slug} is emitted by the classifier but not seeded, "
            "so ingestion will discard any deal classified into it"
        )


def test_uncategorized_is_a_seeded_assignable_slug():
    assert UNCATEGORIZED_SLUG in CATEGORY_SLUGS


class TestFeedPrior:
    """The feeds' own `category_hints` in sources/*.yaml, finally wired up.

    The RSS `<category>` element is useless in practice — Slickdeals emits the
    constant "Frontpage Deals" on every item, IsThereAnyDeal emits none — so the
    feed-level hint is the only category signal the sources actually give us.
    """

    def test_every_source_file_is_loadable(self):
        assert set(load_sources()) >= {
            "slickdeals_frontpage",
            "isthereanydeal",
            "buildapcsales",
            "hip2save",
            "techbargains",
        }

    def test_single_topic_feeds_resolve_to_a_prior(self):
        assert category_prior_for("isthereanydeal") == "gaming.games"
        assert category_prior_for("buildapcsales") == "gaming.pc"
        assert category_prior_for("techbargains") == "electronics"

    def test_cross_category_feed_has_no_prior(self):
        """Slickdeals' frontpage really is everything. Inventing a prior for it
        would be the same mistake as defaulting to electronics."""
        assert category_prior_for("slickdeals_frontpage") is None

    def test_unknown_feed_has_no_prior(self):
        assert category_prior_for("does-not-exist") is None

    @pytest.mark.parametrize("title", NO_SIGNAL_TITLES[:4])
    def test_prior_rescues_titles_the_classifier_cannot_read(self, title):
        """Game titles are proper nouns, so they defeat keyword matching
        entirely — which is exactly the case the old default swallowed."""
        env = {"title": title, "summary_html": ""}
        assert _category_from_envelope(env, [], "gaming.games") == "gaming.games"

    def test_prior_does_not_override_a_confident_classification(self):
        """A prior is a fallback, not an override: an apparel deal on a
        games-hinted feed still files as apparel."""
        env = {"title": "adidas Men's Purechill Shoes", "summary_html": ""}
        assert _category_from_envelope(env, [], "gaming.games") == "apparel.shoes"

    def test_no_prior_and_no_signal_yields_uncategorized(self):
        env = {"title": "The Bueno Publisher Bundle", "summary_html": ""}
        assert _category_from_envelope(env, [], None) == UNCATEGORIZED_SLUG


def test_tie_break_does_not_depend_on_taxonomy_ordering():
    """`max()` returns the first maximal element, and the first entry of
    `_TAXONOMY_DEFS` is `electronics.tv`. Every all-zero tie used to resolve to
    a TV purely because of list order."""
    result = classify_category("zzzz qqqq xxxx")
    assert not result.slug.startswith("electronics")


# Keywords that looked safe in isolation and were not, caught by dumping every
# proposed reclassification against real production titles before applying it.
# Each pair is the false positive and the true positive it must not cost us.
KEYWORD_FALSE_POSITIVES = [
    # "gummies" is candy; supplements say "gummy vitamins"
    ("Jolly Rancher Sour Gummies 6.5-oz", "grocery.pantry"),
    ("Haribo Goldbears Gummy Bears 5-lb", "grocery.pantry"),
    ("Vitafusion Multivitamin Gummies 250ct", "health.supplement"),
    # "spice" is Old Spice, a deodorant
    ("Costco 4-Pk Old Spice Men's Deodorant", "apparel.mens"),
    ("McCormick Taco Seasoning Mix 24-Pack", "grocery.pantry"),
    # "ratchet" is a belt as often as a wrench
    ("CHAOREN Men's Leather Micro-Adjustable Ratchet Belt", "apparel.mens"),
    ('Lexivon Torque Wrenches 1/2"', "tools.power"),
    # "sponge" is makeup
    ("Makeup Sponge 5-Pack Only $2.69", "beauty.skincare"),
    ("Palmolive Dish Soap 32.5oz", "home.cleaning"),
]


@pytest.mark.parametrize("title,expected", KEYWORD_FALSE_POSITIVES)
def test_keywords_do_not_capture_unrelated_products(title, expected):
    assert classify_category(title).slug == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Samsung Galaxy S24 128GB Unlocked", "electronics.phone"),
        ("Samsung Galaxy S23 Ultra 512GB", "electronics.phone"),
    ],
)
def test_model_numbers_do_not_break_the_keyword_boundary(title, expected):
    """A model number runs straight into the product name, so "galaxy s" has to
    reach "Galaxy S24".

    Without this the phone matched no keyword at all and fell through to the
    brand map, where samsung maps to electronics.tv — a Galaxy phone was being
    filed as a television.
    """
    assert classify_category(title).slug == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        # Supplements. These carry no "vitamin" anywhere in the title, which is
        # why they needed their actives named.
        ("Beet Root Gummies Supports Circulation", "health.supplement"),
        ("VitaUp Biotin Gummies 60-Count", "health.supplement"),
        ("Vitafusion Multivitamin Gummies 250ct", "health.supplement"),
        # Candy.
        ("Nerds Gummy Clusters 60-Count Treat Packs", "grocery.pantry"),
        ("Haribo Goldbears Gummy Bears 5-lb", "grocery.pantry"),
        ("6.5-Oz Jolly Rancher Sour Gummies Assorted Fruit Candy", "grocery.pantry"),
    ],
)
def test_candy_gummies_and_supplement_gummies_are_separated(title, expected):
    """The split rides on the plural rule.

    "gummy" singular reaches "Gummy Bears" and "Gummy Clusters" but cannot
    reach "Gummies" — the rule appends s/es to the needle and "gummys" is not
    "gummies" — so bare "gummies" is left free to mean the supplement.
    """
    assert classify_category(title).slug == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        ("ASUS Zenbook 14 OLED (Refurbished, Grade A)", "electronics.laptop"),
        ('Lenovo IdeaPad Slim 3 15.6"', "electronics.laptop"),
        ("LG C4 65 inch OLED TV", "electronics.tv"),
    ],
)
def test_an_oled_laptop_is_not_a_television(title, expected):
    """ "ASUS Zenbook 14 OLED" matched only "oled" and classified as a TV, so
    the laptop model families have to be named."""
    assert classify_category(title).slug == expected


def test_networking_gear_is_owned_by_exactly_one_category():
    """Two categories claiming the same keyword makes an exact score tie, and
    the winner then falls to the embedding — so an unrelated keyword added to
    either side could silently flip every router in the feed.

    Networking lives on electronics.accessory alone.
    """
    owners = {
        definition.slug
        for definition in _TAXONOMY_DEFS
        for keyword in definition.keywords
        if keyword in {"router", "wifi adapter", "usb wifi", "ac1300"}
    }
    assert owners == {"electronics.accessory"}, f"also claimed by {owners}"
