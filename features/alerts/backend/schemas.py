"""Alert and digest schemas — API spec §6.6 and §6.7."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from backend.app.core.wire import Confidence, DecimalStr, Timestamp
from backend.app.db.enums import AlertStatus

MAX_ACTIVE_ALERTS_PER_USER = 20

#: Month 1 matches newly published deals only. There is no continuous merchant
#: price polling, so a price drop on an existing deal will not fire. The field is
#: on every alert so the UI can say this honestly instead of implying otherwise.
AlertScope = Literal["new_deals_only"]


class ParsedAlert(BaseModel):
    category: str | None = None
    attributes: list[str] = Field(default_factory=list)
    max_price: DecimalStr | None = None
    currency: str = "USD"
    brand: str | None = None


class Ambiguity(BaseModel):
    """What the parser could not resolve. Unrecognised tokens land here rather
    than becoming invented enum values."""

    token: str
    reason: str
    suggestions: list[str] = Field(default_factory=list)


class ParseAlertRequest(BaseModel):
    raw_nl_input: str = Field(
        min_length=1, max_length=500, examples=["65-inch OLED under $800"]
    )


class ParseAlertResponse(BaseModel):
    """Parse only — creates nothing. The user edits the chips before anything is
    saved, which the Readiness Review requires."""

    parsed: ParsedAlert
    confidence: dict[str, Confidence] = Field(default_factory=dict)
    ambiguities: list[Ambiguity] = Field(default_factory=list)


class CreateAlertRequest(BaseModel):
    raw_nl_input: str = Field(min_length=1, max_length=500)
    parsed: ParsedAlert = Field(
        description="Re-validated server-side; client-supplied values are not trusted."
    )


class Alert(BaseModel):
    id: uuid.UUID
    raw_nl_input: str = Field(description="The user's own words, rendered verbatim")
    parsed: ParsedAlert
    ambiguities: list[Ambiguity] = Field(default_factory=list)
    status: AlertStatus = AlertStatus.ACTIVE
    scope: AlertScope = "new_deals_only"
    match_count: int = 0
    created_at: Timestamp
    updated_at: Timestamp


class AlertResponse(BaseModel):
    alert: Alert


class AlertListResponse(BaseModel):
    alerts: list[Alert]


class PatchAlertRequest(BaseModel):
    parsed: ParsedAlert | None = None
    status: AlertStatus | None = None


# --------------------------------------------------------------------------- #
# §6.7 Digest
# --------------------------------------------------------------------------- #


class UpdateDigestPrefRequest(BaseModel):
    opted_in: bool
    timezone: str = Field(
        description="IANA name — the digest sends at 09:00 Monday in the user's own time",
        examples=["America/Los_Angeles"],
    )


class DigestPref(BaseModel):
    opted_in: bool
    timezone: str
    last_sent_at: Timestamp | None = None
    next_send_at: Timestamp | None = None


class DigestPrefResponse(BaseModel):
    digest_pref: DigestPref


class DigestPreviewResponse(BaseModel):
    """`would_send` and `reason` let the UI state delivery status honestly —
    including "not enough deals this week", which is a normal outcome."""

    deals: list[object] = Field(default_factory=list)
    would_send: bool
    reason: str | None = None


class UnsubscribeRequest(BaseModel):
    token: str


class UnsubscribeResponse(BaseModel):
    unsubscribed: bool = True
