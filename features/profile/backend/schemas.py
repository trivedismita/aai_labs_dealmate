"""Taste profile schemas — API spec §6.1.

`taste_vector` is never returned to a client. It is an internal artifact, and
exposing it invites the UI to leak model jargon — which the Readiness Review
forbids (§8.5).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from backend.app.core.wire import DecimalStr, Timestamp

BudgetPreference = Literal["budget", "mid", "premium"]


class PriceRange(BaseModel):
    min: DecimalStr | None = None
    max: DecimalStr | None = None
    currency: str = Field(default="USD", description="MVP: USD only")

    @model_validator(mode="after")
    def _ordered(self) -> PriceRange:
        if self.min is not None and self.max is not None and float(self.max) < float(self.min):
            raise ValueError("price_range.max must be >= price_range.min")
        return self


class TasteProfileOut(BaseModel):
    version: int = 1
    categories: list[str] = Field(default_factory=list)
    attributes: list[str] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    merchants: list[str] = Field(default_factory=list)
    price_range: PriceRange = Field(default_factory=PriceRange)
    budget_preference: BudgetPreference | None = None
    updated_at: Timestamp | None = None
    # Deliberately absent: taste_vector, explicit_vector.


class TasteProfileResponse(BaseModel):
    taste_profile: TasteProfileOut


class UpdateTasteProfileRequest(BaseModel):
    """Every slug is validated against the taxonomy; an unknown value is 422
    rather than a silently dropped preference."""

    categories: list[str] = Field(default_factory=list)
    attributes: list[str] = Field(default_factory=list)
    brands: list[str] = Field(default_factory=list)
    merchants: list[str] = Field(default_factory=list)
    price_range: PriceRange = Field(default_factory=PriceRange)
    budget_preference: BudgetPreference | None = None


class UpdateTasteProfileResponse(BaseModel):
    taste_profile: TasteProfileOut
    vector_updated: bool


class RecomputeResponse(BaseModel):
    vector_updated: bool
