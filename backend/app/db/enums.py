"""Native Postgres enum types — DB schema §2.

These are closed sets that only change with a `schema_version` bump, so a native
enum is right: adding a value is a deliberate migration. Taxonomy (categories,
attributes, brands, merchants) is *not* here — API spec §3.4 makes adding a
taxonomy value non-breaking, so those live in lookup tables instead.

The Python members are the source of truth for both the DDL and the wire enums.
"""

from __future__ import annotations

from enum import Enum

import sqlalchemy as sa


class DealStatus(str, Enum):
    EXTRACTING = "extracting"
    NEEDS_REVIEW = "needs_review"
    PUBLISHED = "published"
    REJECTED = "rejected"
    DUPLICATE = "duplicate"
    EXPIRED = "expired"
    FAILED = "failed"


class SourceType(str, Enum):
    RSS = "rss"
    USER_SUBMIT = "user_submit"


class TrustTier(str, Enum):
    VERIFIED = "verified"
    KNOWN = "known"
    UNVERIFIED = "unverified"


class ShippingKind(str, Enum):
    FREE = "free"
    PAID = "paid"
    UNKNOWN = "unknown"


class AvailabilityKind(str, Enum):
    IN_STOCK = "in_stock"
    OUT_OF_STOCK = "out_of_stock"
    UNKNOWN = "unknown"


class EventAction(str, Enum):
    VOTE = "vote"
    SAVE = "save"
    UNSAVE = "unsave"
    HIDE = "hide"
    UNHIDE = "unhide"
    OPEN = "open"


class AlertStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"


class DigestStatus(str, Enum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class ImageStatus(str, Enum):
    PENDING = "pending"
    CACHED = "cached"
    FAILED = "failed"
    NONE = "none"


class EvidenceSource(str, Enum):
    """Lives inside the `evidence` jsonb (§3.7), not as a Postgres type."""

    TITLE = "title"
    DESCRIPTION = "description"
    PAGE = "page"
    RSS = "rss"


def pg_enum(python_enum: type[Enum], name: str, *, create_type: bool = True) -> sa.Enum:
    """Bind a Python enum to a native PG type storing the *values*, not the member names."""
    return sa.Enum(
        python_enum,
        name=name,
        native_enum=True,
        create_type=create_type,
        values_callable=lambda enum_cls: [member.value for member in enum_cls],
    )


#: Type name -> Python enum. Drives creation and teardown in migration 0001.
PG_ENUM_TYPES: dict[str, type[Enum]] = {
    "deal_status": DealStatus,
    "source_type": SourceType,
    "trust_tier": TrustTier,
    "shipping_kind": ShippingKind,
    "availability_kind": AvailabilityKind,
    "event_action": EventAction,
    "alert_status": AlertStatus,
    "digest_status": DigestStatus,
    "image_status": ImageStatus,
}
