"""Data models shared by every part of Tetkik.

All amounts are in the account currency (TRY for the synthetic data).
Evidence IDs that an investigation report may cite:

    T000123          a transaction
    C0007            a customer profile
    A0007            an account
    L012             a watchlist entry
    AL0007           an alert
    M:A0007:2026-09  one month of an account's activity (monthly_profile tool)
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Direction = Literal["in", "out"]
CounterpartyType = Literal["person", "company", "institution"]
Recommendation = Literal["close", "escalate", "need_more_info"]
Confidence = Literal["low", "medium", "high"]


class Customer(BaseModel):
    customer_id: str
    name: str
    kind: Literal["individual", "corporate", "unknown"]
    occupation: str
    # Declared monthly income (individuals) or declared monthly turnover
    # (companies). None when the source data has no KYC profile.
    declared_monthly_income: float | None
    risk_rating: Literal["low", "medium", "high"]
    country: str = "TR"
    birth_year: int | None = None
    onboarded: date
    notes: str = ""


class Account(BaseModel):
    account_id: str
    customer_id: str
    opened: date
    product: str = "vadesiz_tl"


class Transaction(BaseModel):
    tx_id: str
    account_id: str
    ts: datetime
    direction: Direction
    amount: float
    currency: str = "TRY"
    channel: str  # cash, eft, havale, swift, pos, card, atm, internal, crypto
    counterparty: str
    counterparty_type: CounterpartyType = "person"
    counterparty_account: str = ""
    counterparty_country: str = "TR"
    description: str = ""
    branch: str | None = None


class WatchlistEntry(BaseModel):
    entry_id: str
    name: str
    list_type: Literal["sanctions", "pep"]
    country: str
    birth_year: int | None = None
    note: str = ""


class Alert(BaseModel):
    alert_id: str
    rule: str
    customer_id: str
    account_id: str
    created: datetime
    window_start: date
    window_end: date
    score: float
    trigger_tx_ids: list[str]
    summary: str


class Label(BaseModel):
    """Ground truth. Kept in a separate file the agent never reads."""

    alert_id: str
    label: Literal["suspicious", "benign"]
    scenario: str
    # numeric: history and counterparty numbers separate the twins.
    # context: only descriptions and profile fit do; numbers point the wrong way.
    difficulty: Literal["numeric", "context"] = "numeric"


class Finding(BaseModel):
    """Output of a deterministic detection rule."""

    rule: str
    account_id: str
    window_start: date
    window_end: date
    score: float
    tx_ids: list[str]
    summary: str
    metrics: dict[str, float | int | str] = Field(default_factory=dict)


# ---------------------------------------------------------------- report


class Claim(BaseModel):
    text: str = Field(description="One factual sentence in Turkish.")
    evidence: list[str] = Field(
        min_length=1,
        description="Evidence IDs exactly as returned by the tools (T..., C..., L..., M:...).",
    )


class Report(BaseModel):
    alert_id: str
    recommendation: Recommendation = Field(
        description="close = false positive, escalate = refer for a suspicious "
        "transaction report (ŞİB) review, need_more_info = an analyst must ask for documents."
    )
    typology: str = Field(
        description="structuring, pass_through, fan_in, profile_mismatch, high_risk_geo, "
        "watchlist, dormant_reactivation, or none"
    )
    confidence: Confidence
    findings: list[Claim] = Field(default_factory=list, description="Red flags.")
    mitigating: list[Claim] = Field(
        default_factory=list, description="Facts that explain the activity as legitimate."
    )
    narrative: str = Field(
        description="Short investigation summary in Turkish. Cite evidence as [T000123]."
    )
    open_questions: list[str] = Field(default_factory=list)
