"""Typed I/O bus between the model and everything deterministic.

These schemas describe shape only: types, ranges, required fields. Arithmetic
and business rules live in policy.py, because a schema violation means "ask
the model again" while a rule violation means "route to a human".
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .money import Currency

# JSON integers only. Lax mode would turn 12.0 into 12 and "1250" into 1250; strict rejects both.
# (12.5 fails either way.) A whole-dollar integer like 12 still passes: the policy can't catch
# that one if every amount is misread the same way.
Cents = Annotated[
    int,
    Field(
        strict=True,
        ge=0,
        le=10**12,
        description="Integer minor units: cents for USD/EUR/GBP/CHF, whole yen for JPY. Never a decimal.",
    ),
]
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


class TaxCategory(StrEnum):
    MEALS = "meals"
    TRAVEL = "travel"
    LODGING = "lodging"
    SOFTWARE = "software"
    OFFICE_SUPPLIES = "office_supplies"
    PROFESSIONAL_SERVICES = "professional_services"
    OTHER = "other"


class Decision(StrEnum):
    AUTO_APPROVE = "auto_approve"
    HUMAN_REVIEW = "human_review"
    REJECT = "reject"


class Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LineItem(Frozen):
    description: str = Field(min_length=1, max_length=200)
    quantity: int = Field(strict=True, ge=1, le=10_000)
    unit_price_cents: Cents
    line_total_cents: Cents


class FieldConfidence(Frozen):
    vendor_name: Confidence
    invoice_number: Confidence  # part of the duplicate key
    invoice_date: Confidence
    currency: Confidence  # selects the FX conversion
    total_cents: Confidence
    tax_category: Confidence


class ExtractedInvoice(Frozen):
    """The only shape the model is allowed to hand to the deterministic core.

    Every field is required (nullable where optional) so the same JSON Schema
    works with providers whose structured-output modes reject defaults.
    """

    vendor_name: str = Field(min_length=1, max_length=200)
    vendor_country: str = Field(pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2")
    vendor_region: str | None = Field(
        max_length=3, description="ISO 3166-2 subdivision suffix, e.g. 'TX' for US-TX; null if not shown"
    )
    invoice_number: str | None = Field(max_length=64)
    invoice_date: date
    currency: Currency
    prices_include_tax: bool = Field(description="True when printed line prices already include VAT/GST")
    line_items: list[LineItem] = Field(min_length=1, max_length=200)
    subtotal_cents: Cents = Field(description="Amount before tax")
    tax_cents: Cents
    total_cents: Cents = Field(description="Amount payable, including tax")
    tax_category: TaxCategory
    tax_rate_quote_id: str | None = Field(description="quote_id returned by lookup_tax_rate")
    fx_quote_id: str | None = Field(description="quote_id returned by get_fx_rate; null if already base currency")
    field_confidence: FieldConfidence


class AbstainArgs(Frozen):
    reason_code: Literal["unreadable", "not_a_receipt", "multiple_documents", "other"]
    detail: str = Field(max_length=500)


class IngestionRequest(Frozen):
    tenant_id: str = Field(min_length=1, max_length=64)
    submitter_id: str = Field(min_length=1, max_length=64)
    image: bytes = Field(min_length=1, max_length=10 * 1024 * 1024)
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    note: str | None = Field(default=None, max_length=2_000)
    received_at: datetime
