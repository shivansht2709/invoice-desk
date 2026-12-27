"""The two shapes of data that travel through the whole process.

Invoice : what we read off the PDF. Every field may be missing.
Check   : the result of one rule, written so a non-technical person can read it.
"""

import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, field_validator


class LineItem(BaseModel):
    description: str = ""
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None


class Invoice(BaseModel):
    document_type: Literal["invoice", "credit_note", "other"] = "invoice"
    readability: Literal["clear", "partial", "poor"] = "clear"
    vendor_name: str | None = None
    vendor_tax_id: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    po_number: str | None = None
    currency: str | None = None
    line_items: list[LineItem] = []
    subtotal: float | None = None
    tax: float | None = None
    shipping: float | None = None
    total: float | None = None
    bank_account_last4: str | None = None

    @field_validator(
        "vendor_name", "vendor_tax_id", "invoice_number", "po_number", "currency",
        mode="before",
    )
    @classmethod
    def blank_means_missing(cls, value: Any) -> Any:
        """Treat '' and 'N/A' the same as a missing field."""
        if value is None:
            return None
        text = str(value).strip()
        return None if text.lower() in {"", "n/a", "na", "none", "null", "-"} else text

    @field_validator("invoice_date", "due_date", mode="before")
    @classmethod
    def bad_date_means_missing(cls, value: Any) -> Any:
        """An unreadable date is a missing date, not a crash."""
        if value is None or isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value).strip()[:10])
        except ValueError:
            return None

    @field_validator("bank_account_last4", mode="before")
    @classmethod
    def keep_last_four_only(cls, value: Any) -> Any:
        """Never store a full account number."""
        digits = re.sub(r"\D", "", str(value or ""))
        return digits[-4:] if len(digits) >= 4 else None

    @property
    def net(self) -> float | None:
        """Amount before sales tax. Purchase orders are written before tax,
        so this is the number we compare with a PO."""
        if self.total is None:
            return None
        return round(self.total - (self.tax or 0), 2)


# pass   : fine
# info   : worth knowing, does not change the decision
# review : a person must look at it
# reject : must not be paid
Status = Literal["pass", "info", "review", "reject"]


@dataclass
class Check:
    code: str     # short machine name, e.g. "bank_changed"
    title: str    # what was checked
    status: Status
    detail: str   # what we found, in plain English

    def to_dict(self) -> dict:
        return asdict(self)


def count(number: int, word: str) -> str:
    """count(1, 'page') -> '1 page', count(2, 'page') -> '2 pages'"""
    return f"{number} {word}" if number == 1 else f"{number} {word}s"


def money(value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"-${abs(value):,.2f}" if value < 0 else f"${value:,.2f}"
