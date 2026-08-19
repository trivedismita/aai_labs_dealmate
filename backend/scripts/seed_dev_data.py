#!/usr/bin/env python
"""Seed a local database with a demo account and a published feed.

Migration 0003 seeds the reference tables — taxonomy, attributes, brands, the
merchant allowlist. It deliberately seeds no deals, because reference data is
part of the schema and sample content is not. This script fills that gap for
local development so `GET /v1/feed` returns something on a fresh clone.

Everything here uses slugs that exist in the seeded taxonomy, so the foreign
keys hold and the feed's ranking has real categories to match against.

Idempotent: re-running updates the existing rows rather than duplicating them.
Deals are keyed on `canonical_url`, which is the layer-1 dedupe key anyway.

    python backend/scripts/seed_dev_data.py
    python backend/scripts/seed_dev_data.py --reset   # delete seeded deals first
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import sqlalchemy as sa
from argon2 import PasswordHasher

from backend.app.db.base import import_all_models
from backend.app.db.session import get_sessionmaker
from features.auth.backend.models import User
from features.deals.backend.models import Deal
from features.profile.backend.embedding import (
    compute_explicit_vector,
    compute_taste_vector,
    embed_deal,
)
from features.profile.backend.models import TasteProfile

# `deals` foreign-keys `rss_feeds`, which no import above pulls in. Without the
# full registry SQLAlchemy cannot resolve the mapper.
import_all_models()

# Not `demo@dealmate.test`: email-validator rejects the reserved `.test` TLD, so
# the seeded account would exist but be unable to log in through `EmailStr`.
DEMO_EMAIL = "demo@example.com"
#: Twelve characters, matching MIN_PASSWORD_LENGTH. Printed on every run — this
#: account exists to be logged into, not to be secret.
DEMO_PASSWORD = "dealmate-demo"
DEMO_DISPLAY_NAME = "Demo"

NOW = datetime.now(timezone.utc)


class Seed(NamedTuple):
    slug: str
    merchant: str
    title: str
    category: str
    brand: str | None
    current: str
    list_price: str | None
    attributes: list[str]
    image: str
    #: Hours from now. None means no expiry, which forces expiry_confidence to 0.
    expires_in_h: int | None = None
    saves: int = 0
    votes: int = 0
    opens: int = 0


def _img(photo_id: str) -> str:
    return (
        f"https://images.unsplash.com/photo-{photo_id}?q=80&w=800&auto=format&fit=crop"
    )


DEALS: list[Seed] = [
    Seed(
        "lg-c4-65-oled",
        "bestbuy",
        'LG C4 65" OLED evo 4K Smart TV (OLED65C4PUA)',
        "electronics.tv",
        "lg",
        "1296.99",
        "2699.99",
        ["oled", "65-inch", "4k", "120hz-plus", "smart-tv"],
        _img("1593642632823-8f785ba67e45"),
        expires_in_h=42,
        saves=124,
        votes=61,
        opens=430,
    ),
    Seed(
        "samsung-s90d-55",
        "amazon",
        'Samsung S90D 55" OLED 4K Smart TV (2024)',
        "electronics.tv",
        "samsung",
        "1097.99",
        "1599.99",
        ["oled", "55-inch", "4k", "smart-tv"],
        _img("1461151304267-38535e780c79"),
        saves=71,
        votes=30,
        opens=210,
    ),
    Seed(
        "tcl-qm8-75",
        "walmart",
        'TCL QM8 75" QLED Mini-LED 4K TV',
        "electronics.tv",
        "tcl",
        "999.99",
        "1699.99",
        ["qled", "mini-led", "75-inch", "4k", "smart-tv"],
        _img("1571415060716-baff5f717c3a"),
        expires_in_h=11,
        saves=58,
        votes=22,
        opens=180,
    ),
    Seed(
        "sony-wh1000xm5",
        "bestbuy",
        "Sony WH-1000XM5 Wireless Noise Cancelling Headphones",
        "electronics.audio",
        "sony",
        "278.00",
        "399.99",
        ["wireless", "bluetooth"],
        _img("1546868871-7041f2a55e12"),
        expires_in_h=9,
        saves=97,
        votes=54,
        opens=390,
    ),
    Seed(
        "bose-qc-ultra",
        "amazon",
        "Bose QuietComfort Ultra Wireless Headphones",
        "electronics.audio",
        "bose",
        "299.00",
        "429.00",
        ["wireless", "bluetooth"],
        _img("1583394838336-acd977736f90"),
        saves=88,
        votes=41,
        opens=260,
    ),
    Seed(
        "anker-soundcore-p40",
        "amazon",
        "Anker Soundcore Liberty 4 NC Earbuds",
        "electronics.audio",
        "anker",
        "79.99",
        "129.99",
        ["wireless", "bluetooth", "portable"],
        _img("1590658268037-6bf12165a8df"),
        saves=44,
        votes=19,
        opens=150,
    ),
    Seed(
        "apple-airpods-4",
        "target",
        "Apple AirPods 4 with Active Noise Cancellation",
        "electronics.audio",
        "apple",
        "119.00",
        "179.00",
        ["wireless", "bluetooth"],
        _img("1600294037681-c80b4cb5b434"),
        expires_in_h=6,
        saves=210,
        votes=98,
        opens=720,
    ),
    Seed(
        "dell-xps-14",
        "bhphotovideo",
        "Dell XPS 14 Laptop — Core Ultra 7, 16GB, 512GB",
        "electronics.laptop",
        "dell",
        "1199.00",
        "1699.00",
        ["wifi-6"],
        _img("1496181133206-80ce9b88a853"),
        saves=39,
        votes=17,
        opens=140,
    ),
    Seed(
        "lenovo-slim-7",
        "costco",
        'Lenovo Slim 7i 14" OLED Laptop — Core Ultra 7',
        "electronics.laptop",
        "lenovo",
        "899.99",
        "1249.99",
        ["oled", "wifi-6"],
        _img("1541807084-5c52b6b3adef"),
        saves=27,
        votes=11,
        opens=98,
    ),
    Seed(
        "asus-zenbook-refurb",
        "newegg",
        "ASUS Zenbook 14 OLED (Refurbished, Grade A)",
        "electronics.laptop",
        "asus",
        "649.00",
        "1099.00",
        ["oled", "refurbished"],
        _img("1517336714731-489689fd1ca8"),
        saves=18,
        votes=9,
        opens=64,
    ),
    Seed(
        "apple-watch-s10",
        "bestbuy",
        "Apple Watch Series 10 46mm GPS",
        "electronics.wearable",
        "apple",
        "349.00",
        "429.00",
        ["bluetooth", "wireless"],
        _img("1508685096489-7aacd43bd3b1"),
        expires_in_h=50,
        saves=73,
        votes=35,
        opens=240,
    ),
    Seed(
        "samsung-galaxy-s24",
        "amazon",
        "Samsung Galaxy S24 128GB Unlocked",
        "electronics.phone",
        "samsung",
        "649.99",
        "799.99",
        ["wifi-6", "wireless"],
        _img("1610945415295-d9bbf067e59c"),
        saves=52,
        votes=26,
        opens=190,
    ),
    Seed(
        "dyson-v15",
        "target",
        "Dyson V15 Detect Cordless Vacuum",
        "home.appliance",
        "dyson",
        "549.99",
        "749.99",
        ["cordless", "wireless"],
        _img("1558618666-fcd25c85cd64"),
        saves=64,
        votes=29,
        opens=205,
    ),
    Seed(
        "instant-pot-duo",
        "walmart",
        "Instant Pot Duo 7-in-1 Electric Pressure Cooker, 6Qt",
        "home.kitchen",
        "instant-pot",
        "79.00",
        "99.99",
        ["stackable"],
        _img("1585515320310-259814833e62"),
        saves=56,
        votes=24,
        opens=175,
    ),
    Seed(
        "stagg-ekg",
        "amazon",
        "Fellow Stagg EKG Electric Pour-Over Kettle — Matte Black",
        "home.kitchen",
        None,
        "144.00",
        "165.00",
        ["cordless"],
        _img("1544787219-7f47ccb76574"),
        saves=64,
        votes=27,
        opens=188,
    ),
    Seed(
        "aeropress-go",
        "amazon",
        "AeroPress Go Travel Coffee Press — 15oz with Lid",
        "home.kitchen",
        None,
        "34.00",
        "45.00",
        ["portable"],
        _img("1523275335684-37898b6baf30"),
        saves=27,
        votes=12,
        opens=90,
    ),
    Seed(
        "dewalt-drill-kit",
        "homedepot",
        "DEWALT 20V MAX Cordless Drill/Driver Kit",
        "tools.power",
        "dewalt",
        "99.00",
        "179.00",
        ["cordless"],
        _img("1504148455328-c376907d081c"),
        expires_in_h=30,
        saves=41,
        votes=18,
        opens=130,
    ),
    Seed(
        "nintendo-switch-oled",
        "target",
        "Nintendo Switch OLED Model — White Joy-Con",
        "gaming.console",
        "nintendo",
        "299.00",
        "349.99",
        ["oled", "portable"],
        _img("1578303512597-81e6cc155b3e"),
        saves=83,
        votes=44,
        opens=310,
    ),
    Seed(
        "xbox-series-x",
        "walmart",
        "Xbox Series X 1TB Console",
        "gaming.console",
        "microsoft",
        "399.00",
        "499.99",
        ["wifi-6"],
        _img("1621259182978-fbf93132d53d"),
        saves=47,
        votes=25,
        opens=170,
    ),
    Seed(
        "logitech-mx-mechanical",
        "bestbuy",
        "Logitech MX Mechanical Mini Wireless Keyboard",
        "gaming.pc",
        "logitech",
        "129.00",
        "169.99",
        ["wireless", "bluetooth"],
        _img("1586920740099-1b0e10c2c10d"),
        saves=48,
        votes=21,
        opens=160,
    ),
    Seed(
        "nike-pegasus-41",
        "amazon",
        "Nike Pegasus 41 Road Running Shoes",
        "apparel.shoes",
        "nike",
        "98.00",
        "140.00",
        ["portable"],
        _img("1595950653106-6c9ebd614d3a"),
        saves=22,
        votes=10,
        opens=80,
    ),
    Seed(
        "adidas-ultraboost",
        "target",
        "adidas Ultraboost 5 Running Shoes",
        "apparel.shoes",
        "adidas",
        "119.00",
        "190.00",
        ["portable"],
        _img("1542291026-7eec264c27ff"),
        expires_in_h=60,
        saves=35,
        votes=15,
        opens=120,
    ),
    Seed(
        "coleman-tent-6",
        "walmart",
        "Coleman Skydome 6-Person Camping Tent",
        "outdoors.camping",
        None,
        "119.00",
        "189.99",
        ["portable"],
        _img("1504280390367-361c6d9f38f4"),
        saves=19,
        votes=8,
        opens=70,
    ),
    Seed(
        "samsonite-carryon",
        "costco",
        "Samsonite Freeform Hardside Carry-On Spinner",
        "travel.luggage",
        None,
        "129.99",
        "199.99",
        ["portable", "stackable"],
        _img("1565026057447-bc90a3dceb87"),
        saves=37,
        votes=16,
        opens=110,
    ),
]

#: Onboarding answers for the demo account, chosen so the personalised path has
#: obvious winners in the seeded set without matching everything.
DEMO_TASTE = {
    "categories": ["electronics.tv", "electronics.audio", "home.kitchen"],
    "attributes": ["oled", "wireless", "4k"],
    "brands": ["lg", "sony", "bose"],
    "merchants": ["amazon", "bestbuy"],
    "price_min": Decimal(0),
    "price_max": Decimal(1500),
    "currency": "USD",
    "budget_preference": "mid",
}


def seed_deals(db) -> tuple[int, int]:
    created = updated = 0
    for index, item in enumerate(DEALS):
        canonical_url = f"https://www.{_domain(db, item.merchant)}/dp/{item.slug}"
        expires_at = (
            NOW + timedelta(hours=item.expires_in_h)
            if item.expires_in_h is not None
            else None
        )
        values = dict(
            fingerprint=hashlib.sha256(canonical_url.encode()).hexdigest(),
            product_key=item.slug,
            status="published",
            source_type="user_submit",
            merchant_id=item.merchant,
            title=item.title,
            brand_slug=item.brand,
            # image_key normally holds an object-store key; the feed's
            # image_url_for() passes an absolute https value straight through so
            # local seed data renders without an object store to run.
            # Since we don't actually download/cache to the object store in MVP,
            # this external URL is a temporary fallback — mark pending, not cached.
            image_key=item.image,
            image_status="pending",
            image_width=800,
            image_height=600,
            category_slug=item.category,
            attributes=item.attributes,
            price_current=Decimal(item.current),
            price_currency="USD",
            price_list=Decimal(item.list_price) if item.list_price else None,
            price_shipping="free",
            availability="in_stock",
            expires_at=expires_at,
            # The CHECK pins confidence to 0 when there is no date to be
            # confident about; 0.85 clears the 0.7 show_expiry threshold.
            expiry_confidence=0.85 if expires_at else 0.0,
            confirmed_critical=True,
            stats_saves=item.saves,
            stats_votes=item.votes,
            stats_opens=item.opens,
            # Staggered so "newest" is a meaningful sort in the seeded feed.
            published_at=NOW - timedelta(hours=index * 5 + 1),
            updated_at=NOW,
            # Embedded here rather than left for backfill_embeddings.py. A deal
            # with a NULL embedding is still a candidate (0002 orders nullslast)
            # but contributes nothing to W_SIMILARITY, so a freshly seeded
            # database ranked as if pgvector were switched off — and did it
            # silently, because the taxonomy path still returns a plausible
            # feed. The publish path (deals.py) already embeds on write; seeding
            # is the only way a published deal reaches the table without one.
            embedding=embed_deal(
                item.title,
                category_slug=item.category,
                attributes=item.attributes,
                brand_slug=item.brand,
                merchant_id=item.merchant,
            ),
        )

        existing = db.scalar(sa.select(Deal).where(Deal.canonical_url == canonical_url))
        if existing is None:
            db.add(Deal(canonical_url=canonical_url, **values))
            created += 1
        else:
            for key, value in values.items():
                setattr(existing, key, value)
            updated += 1
    return created, updated


def seed_demo_user(db) -> User:
    user = db.scalar(sa.select(User).where(User.email == DEMO_EMAIL))
    if user is None:
        user = User(
            email=DEMO_EMAIL,
            password_hash=PasswordHasher().hash(DEMO_PASSWORD),
            display_name=DEMO_DISPLAY_NAME,
        )
        db.add(user)
        db.flush()
    else:
        user.password_hash = PasswordHasher().hash(DEMO_PASSWORD)

    explicit = compute_explicit_vector(
        DEMO_TASTE["categories"],
        DEMO_TASTE["attributes"],
        DEMO_TASTE["brands"],
        DEMO_TASTE["merchants"],
        str(DEMO_TASTE["price_min"]),
        str(DEMO_TASTE["price_max"]),
        DEMO_TASTE["currency"],
        DEMO_TASTE["budget_preference"],
    )
    profile = db.get(TasteProfile, user.id)
    if profile is None:
        profile = TasteProfile(user_id=user.id, version=1)
        db.add(profile)
    for key, value in DEMO_TASTE.items():
        setattr(profile, key, value)
    profile.explicit_vector = explicit
    profile.taste_vector = compute_taste_vector(explicit, None)
    profile.updated_at = NOW

    user.onboarding_completed = True
    user.onboarding_completed_at = NOW
    return user


def seed_demo_alerts(db, user: User) -> int:
    """Give the demo account alerts that already have matches.

    Alerts are `new_deals_only` (§6.6), so one created right now matches nothing
    until the next publish — correct, but it makes the alerts tab look broken on
    a fresh clone. These are backdated ahead of the seeded deals and then
    backfilled through the same matcher the publish path uses, so the matches
    are real rows produced by real matching rather than fixtures.
    """
    from features.alerts.backend.matching import backfill_alert
    from features.alerts.backend.models import Alert

    # Earlier than every seeded deal, so all of them are "new" to these alerts.
    created = NOW - timedelta(days=30)
    wanted = [
        (
            "OLED TV under $1400",
            {
                "category": "electronics.tv",
                "attributes": ["oled"],
                "max_price": "1400.00",
                "currency": "USD",
            },
        ),
        (
            "wireless headphones under $300",
            {
                "category": "electronics.audio",
                "attributes": ["wireless"],
                "max_price": "300.00",
                "currency": "USD",
            },
        ),
    ]

    matched = 0
    for raw, parsed in wanted:
        row = db.scalar(
            sa.select(Alert).where(Alert.user_id == user.id, Alert.raw_nl_input == raw)
        )
        if row is None:
            row = Alert(
                user_id=user.id,
                raw_nl_input=raw,
                parsed=parsed,
                confidence={},
                ambiguities=[],
                status="active",
                scope="new_deals_only",
                created_at=created,
                updated_at=created,
            )
            db.add(row)
            db.flush()
        else:
            row.parsed = parsed
        matched += backfill_alert(db, row)
    return matched


def _domain(db, merchant_id: str) -> str:
    from features.deals.backend.models import Merchant

    merchant = db.get(Merchant, merchant_id)
    if merchant is None:
        raise SystemExit(
            f"merchant {merchant_id!r} is not in the allowlist — "
            "run `alembic -c backend/alembic.ini upgrade head` first"
        )
    return merchant.domain


def reset_deals(db) -> int:
    """Drop the seeded deals and everything that references them."""
    slugs = [item.slug for item in DEALS]
    ids = db.scalars(sa.select(Deal.deal_id).where(Deal.product_key.in_(slugs))).all()
    if not ids:
        return 0
    # correction_events is ON DELETE RESTRICT by design (§4.5) — it must outlive
    # the deal it describes. Nothing corrects a seeded deal, but say so loudly
    # rather than letting the delete fail with a bare FK error if that changes.
    corrected = db.execute(
        sa.text("SELECT count(*) FROM correction_events WHERE deal_id = ANY(:ids)"),
        {"ids": list(ids)},
    ).scalar()
    if corrected:
        raise SystemExit(
            f"{corrected} correction_events reference seeded deals. Those are the "
            "research asset and are never deleted — reset the database instead: "
            "./scripts/dev.sh reset"
        )
    for table in ("behavioral_events", "user_deal_states", "alert_matches"):
        db.execute(
            sa.text(f"DELETE FROM {table} WHERE deal_id = ANY(:ids)"),
            {"ids": list(ids)},
        )
    db.execute(sa.delete(Deal).where(Deal.deal_id.in_(ids)))
    return len(ids)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reset", action="store_true", help="delete the seeded deals before inserting"
    )
    args = parser.parse_args()

    with get_sessionmaker()() as db:
        if args.reset:
            print(f"removed {reset_deals(db)} seeded deals")
        created, updated = seed_deals(db)
        user = seed_demo_user(db)
        alert_matches = seed_demo_alerts(db, user)
        db.commit()

    print(f"deals:  {created} created, {updated} updated")
    print(f"demo account: {DEMO_EMAIL} / {DEMO_PASSWORD}  (user_id={user.id})")
    print("taste profile: " + ", ".join(DEMO_TASTE["categories"]))
    print(f"alerts: 2 seeded, {alert_matches} matches backfilled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
