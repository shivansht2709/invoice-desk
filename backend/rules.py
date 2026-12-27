"""The business rules. Plain Python, no AI, no database.

Each function takes data in and returns a list of Checks. The decision is
simply the most serious check:

    any "reject"  -> rejected   (only when there is no legitimate way to pay it)
    any "review"  -> held       (a person decides)
    otherwise     -> approved
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher

from .models import Check, Invoice, count, money

# ---- Policy: the numbers an AP manager would want to change ----
TOLERANCE_PERCENT = 0.02     # an invoice may exceed its PO by 2 percent...
TOLERANCE_MAX = 100.00       # ...but never by more than $100
PRICE_TOLERANCE = 0.02       # unit price may exceed the PO price by 2 percent
ROUNDING = 0.05              # ignore differences of a few cents
MAX_AGE_DAYS = 365           # older invoices need a person
VENDOR_NAME_MATCH = 0.85     # how similar two vendor names must be
PO_GUESS_MIN = 0.60          # minimum score to suggest a PO
PO_GUESS_LEAD = 0.15         # and it must beat the runner-up by this much


# --------------------------------------------------------------- helpers

def similarity(a: str, b: str) -> float:
    """0 = nothing in common, 1 = identical."""
    clean = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return SequenceMatcher(None, clean(a), clean(b)).ratio()


def simple_name(name: str) -> str:
    """'Brightline Office Supply, Inc.' -> 'brightline office supply'"""
    name = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and "))
    name = re.sub(r"\b(incorporated|inc|llc|ltd|limited|corp|corporation|co|company)\b", " ", name)
    return " ".join(name.split())


def canonical_number(number: str) -> str:
    """Strip the changes people make when resending an invoice.

    'IL-7731', 'il 7731', 'IL-7731-A', 'IL7731 COPY' and 'IL-7731 Rev2' all
    become 'IL7731'. A numeric ending such as '-2' is kept, because vendors
    use it for genuine part-bills.
    """
    text = re.sub(r"[^A-Z0-9]", "", number.upper())
    return re.sub(r"(?<=\d)(REVISED|REV\d*|COPY|DUPLICATE|DUP|RESEND|R\d+|[A-Z])$", "", text)


def po_key(number: str) -> str:
    """'PO-4501', 'po 4501' and '#4501' all become '4501'."""
    return re.sub(r"^PO", "", re.sub(r"[^A-Z0-9]", "", number.upper()))


# --------------------------------------------------------------- validate

def check_document(inv: Invoice, pdf_text: str, is_scan: bool, today: date) -> list[Check]:
    checks: list[Check] = []

    if inv.document_type != "invoice":
        kind = "a credit note" if inv.document_type == "credit_note" else "not an invoice"
        checks.append(Check("wrong_document", "Document type", "review",
                            f"This looks like {kind}, so it can't be paid as an invoice."))

    if inv.readability == "poor":
        checks.append(Check("unreadable", "Readability", "review",
                            "The document is very hard to read. The extracted values may be wrong."))

    required = {
        "vendor name": inv.vendor_name, "invoice number": inv.invoice_number,
        "invoice date": inv.invoice_date, "total": inv.total,
    }
    missing = [name for name, value in required.items() if value is None]
    checks.append(
        Check("missing_fields", "Required details", "review", f"Missing: {', '.join(missing)}.")
        if missing else
        Check("required_fields", "Required details", "pass",
              "Vendor, invoice number, date and total are all present.")
    )

    if inv.total is not None and inv.total <= 0:
        checks.append(Check("bad_total", "Invoice total", "review",
                            f"The total is {money(inv.total)}. A payable invoice must be above zero."))

    if inv.currency and inv.currency.upper() not in {"USD", "US$", "$"}:
        checks.append(Check("currency", "Currency", "review",
                            f"Billed in {inv.currency.upper()}, but purchase orders are in USD."))

    checks += _check_arithmetic(inv)

    if inv.invoice_date:
        if inv.invoice_date > today + timedelta(days=1):
            checks.append(Check("future_date", "Invoice date", "review",
                                f"Dated {inv.invoice_date}, which is in the future."))
        elif (today - inv.invoice_date).days > MAX_AGE_DAYS:
            checks.append(Check("old_invoice", "Invoice date", "review",
                                f"Dated {inv.invoice_date}, more than a year ago."))

    checks += _check_against_text(inv, pdf_text, is_scan)
    return checks


def _check_arithmetic(inv: Invoice) -> list[Check]:
    if inv.total is None:
        return []
    problems = []

    for item in inv.line_items:
        if None not in (item.quantity, item.unit_price, item.amount):
            expected = item.quantity * item.unit_price
            if abs(expected - item.amount) > ROUNDING:
                problems.append(f"\"{item.description}\" should be {money(expected)}, "
                                f"but shows {money(item.amount)}")

    lines = [item.amount for item in inv.line_items if item.amount is not None]
    lines_total = sum(lines) if lines and len(lines) == len(inv.line_items) else None
    extras = (inv.tax or 0) + (inv.shipping or 0)

    if lines_total is not None and inv.subtotal is not None:
        # Some vendors list shipping as a line item, so accept both.
        if min(abs(lines_total - inv.subtotal),
               abs(lines_total - inv.subtotal - (inv.shipping or 0))) > ROUNDING:
            problems.append(f"lines add up to {money(lines_total)}, "
                            f"but the subtotal shows {money(inv.subtotal)}")

    base = inv.subtotal if inv.subtotal is not None else lines_total
    if base is not None:
        # Accept tax added on top, or already included in the prices.
        if min(abs(base + extras - inv.total), abs(base - inv.total)) > ROUNDING:
            problems.append(f"the parts add up to {money(base + extras)}, "
                            f"but the total shows {money(inv.total)}")

    if problems:
        return [Check("arithmetic", "Arithmetic", "review",
                      "The numbers don't add up: " + "; ".join(problems) + ".")]
    if base is None:
        return [Check("arithmetic_unknown", "Arithmetic", "info",
                      "Only a total is shown, so there was nothing to add up.")]
    return [Check("arithmetic_ok", "Arithmetic", "pass",
                  f"Lines, tax and shipping add up to {money(inv.total)}.")]


def _check_against_text(inv: Invoice, pdf_text: str, is_scan: bool) -> list[Check]:
    """Catch AI mistakes: the key values must literally appear in the PDF's text."""
    if is_scan:
        return [Check("scan", "Source check", "info",
                      "This is a scanned image, so values can't be confirmed against the file's text.")]
    text = re.sub(r"[\s,]", "", pdf_text).upper()
    missing = []
    if inv.total is not None and f"{inv.total:.2f}" not in text:
        missing.append(f"total {money(inv.total)}")
    if inv.invoice_number and re.sub(r"[\s,]", "", inv.invoice_number).upper() not in text:
        missing.append(f"invoice number {inv.invoice_number}")
    if missing:
        return [Check("not_in_text", "Source check", "review",
                      f"Couldn't find {' or '.join(missing)} in the PDF's own text. "
                      "It may have been misread.")]
    return [Check("in_text", "Source check", "pass",
                  "The extracted values also appear in the PDF's own text.")]


# --------------------------------------------------------------- vendor

def check_vendor(inv: Invoice, vendors: list[dict]) -> tuple[dict | None, list[Check]]:
    if not inv.vendor_name and not inv.vendor_tax_id:
        return None, [Check("vendor_unknown", "Approved vendor", "review",
                            "The invoice doesn't say who sent it.")]

    name = inv.vendor_name or ""
    digits = lambda s: re.sub(r"\D", "", s or "")
    score = lambda v: SequenceMatcher(None, simple_name(name), simple_name(v["name"])).ratio()

    vendor = next((v for v in vendors
                   if inv.vendor_tax_id and digits(v["tax_id"]) == digits(inv.vendor_tax_id)), None)
    matched_by_tax_id = vendor is not None
    if vendor is None and name:
        best = max(vendors, key=score, default=None)
        if best and score(best) >= VENDOR_NAME_MATCH:
            vendor = best

    if vendor is None:
        return None, [Check("vendor_unknown", "Approved vendor", "review",
                            f"\"{name or 'This vendor'}\" isn't on the approved vendor list.")]

    if vendor["status"] == "blocked":
        return vendor, [Check("vendor_blocked", "Approved vendor", "reject",
                              f"{vendor['name']} is blocked. No payments are allowed.")]

    checks = [Check("vendor_ok", "Approved vendor", "pass", f"{vendor['name']} is approved.")]

    if matched_by_tax_id and name and score(vendor) < 0.6:
        checks.append(Check("vendor_name_mismatch", "Vendor identity", "review",
                            f"The tax ID belongs to {vendor['name']}, but the invoice says \"{name}\"."))
    elif inv.vendor_tax_id and not matched_by_tax_id:
        checks.append(Check("vendor_tax_mismatch", "Vendor identity", "review",
                            f"The tax ID {inv.vendor_tax_id} doesn't match our record for {vendor['name']}."))

    if inv.bank_account_last4 is None:
        checks.append(Check("bank_missing", "Bank account", "info",
                            f"None printed. Payment would use the account on file, ending {vendor['bank_last4']}."))
    elif inv.bank_account_last4 != vendor["bank_last4"]:
        checks.append(Check("bank_changed", "Bank account", "review",
                            f"The invoice asks for payment to an account ending {inv.bank_account_last4}. "
                            f"Our record ends {vendor['bank_last4']}. This is a common sign of payment fraud."))
    else:
        checks.append(Check("bank_ok", "Bank account", "pass",
                            f"The account ending {vendor['bank_last4']} matches our record."))
    return vendor, checks


# --------------------------------------------------------------- duplicates

def check_duplicate(inv: Invoice, vendor: dict | None, ledger: list[dict], file_hash: str) -> list[Check]:
    """ledger = invoices already approved or waiting for review."""
    title = "Duplicate check"
    for old in ledger:
        if old["file_hash"] == file_hash:
            return [Check("duplicate", title, "reject",
                          f"This exact file was already processed as invoice {old['invoice_number'] or 'without a number'}.")]
    if vendor is None:
        return [Check("duplicate_unknown", title, "info",
                      "Only the file itself could be compared, because the vendor is unknown.")]

    earlier = [old for old in ledger if old["vendor_id"] == vendor["id"]]
    same_amount = lambda old: inv.total is not None and abs(old["total"] - inv.total) <= 0.01

    if inv.invoice_number:
        mine = canonical_number(inv.invoice_number)
        for old in earlier:
            if old["invoice_number"] and canonical_number(old["invoice_number"]) == mine:
                if same_amount(old):
                    disguised = old["invoice_number"].upper() != inv.invoice_number.upper()
                    note = " The number was changed slightly, but it's the same bill." if disguised else ""
                    return [Check("duplicate", title, "reject",
                                  f"{inv.invoice_number} matches {old['invoice_number']} from "
                                  f"{old['invoice_date']}, for the same {money(inv.total)}.{note}")]
                return [Check("duplicate_changed", title, "review",
                              f"{inv.invoice_number} matches {old['invoice_number']}, but the amount changed from "
                              f"{money(old['total'])} to {money(inv.total)}. It may be a correction. "
                              "Approving both could pay the vendor twice.")]

    for old in earlier:
        same_date = inv.invoice_date and str(old["invoice_date"]) == str(inv.invoice_date)
        if same_amount(old) and (same_date or not inv.invoice_number):
            return [Check("duplicate_possible", title, "review",
                          f"Invoice {old['invoice_number']} from this vendor has the same amount, "
                          f"{money(inv.total)}. This could be the same bill.")]

    return [Check("duplicate_none", title, "pass",
                  f"Compared with {count(len(earlier), 'earlier invoice')} from this vendor. No match.")]


# --------------------------------------------------------------- purchase order

@dataclass
class PoMatch:
    po: dict | None = None
    inferred: bool = False
    checks: list[Check] = field(default_factory=list)


def match_po(inv: Invoice, vendor: dict | None, pos: list[dict]) -> PoMatch:
    """pos = every purchase order, each with its current 'remaining' balance."""
    title = "Purchase order"
    match = PoMatch()

    if inv.po_number:
        match.po = next((po for po in pos if po_key(po["number"]) == po_key(inv.po_number)), None)
        if match.po is None:
            match.checks.append(Check("po_not_found", title, "review",
                                      f"{inv.po_number} is on the invoice, but it doesn't exist in our system."))
        elif vendor and match.po["vendor_id"] != vendor["id"]:
            match.checks.append(Check("po_wrong_vendor", title, "review",
                                      f"{match.po['number']} was issued to a different vendor."))
            match.po = None
        else:
            match.checks.append(Check("po_found", title, "pass",
                                      f"{match.po['number']} is printed on the invoice and belongs to this vendor."
                                      if vendor else f"{match.po['number']} is printed on the invoice."))

    if match.po is None:
        guess, score = _infer_po(inv, vendor, pos)
        if guess:
            match.po, match.inferred = guess, True
            match.checks.append(Check("po_inferred", title, "review",
                                      f"No usable PO number. {guess['number']} is the best match "
                                      f"(score {score:.0%}, based on items, amount and date). Please confirm it."))
        elif not inv.po_number:
            match.checks.append(Check("po_missing", title, "review",
                                      "No PO number, and no open purchase order is a clear match."))

    if match.po:
        match.checks += _check_po_balance(inv, match.po) + _check_prices(inv, match.po)
    return match


def _infer_po(inv: Invoice, vendor: dict | None, pos: list[dict]) -> tuple[dict | None, float]:
    """Score each open PO for this vendor: 50% items, 30% amount, 20% date."""
    if vendor is None:
        return None, 0
    scored = []
    for po in pos:
        if po["vendor_id"] != vendor["id"] or po["status"] != "open":
            continue
        best_per_line = [
            max((similarity(item.description, line["description"]) for line in po["lines"]), default=0)
            for item in inv.line_items if item.description
        ]
        items = sum(best_per_line) / len(best_per_line) if best_per_line else 0

        amount = 0.0
        if inv.net is not None and po["remaining"] > 0:
            if abs(inv.net - po["remaining"]) <= po["remaining"] * TOLERANCE_PERCENT:
                amount = 1.0   # bills exactly what is left
            elif inv.net < po["remaining"]:
                amount = 0.5   # could be a part-bill

        issued = date.fromisoformat(po["issued"])
        dated = 1.0 if inv.invoice_date and inv.invoice_date >= issued else 0.0
        scored.append((0.5 * items + 0.3 * amount + 0.2 * dated, po))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    if not scored or scored[0][0] < PO_GUESS_MIN:
        return None, 0
    if len(scored) > 1 and scored[0][0] - scored[1][0] < PO_GUESS_LEAD:
        return None, 0   # too close to call: better to ask than to guess
    return scored[0][1], scored[0][0]


def _check_po_balance(inv: Invoice, po: dict) -> list[Check]:
    title = "PO balance"
    if po["status"] != "open":
        return [Check("po_closed", title, "review", f"{po['number']} is closed.")]
    if inv.net is None:
        return []

    remaining, billed = po["remaining"], po["amount"] - po["remaining"]
    over = round(inv.net - remaining, 2)
    tolerance = min(po["amount"] * TOLERANCE_PERCENT, TOLERANCE_MAX)
    context = (f"{po['number']} is for {money(po['amount'])}, with {money(billed)} already billed "
               f"and {money(remaining)} left. This invoice is {money(inv.net)} before tax.")

    if over <= 0:
        return [Check("po_balance_ok", title, "pass", context)]
    if remaining > 0 and over <= tolerance:
        return [Check("po_within_tolerance", title, "info",
                      f"{context} That is {money(over)} over, within the {money(tolerance)} tolerance.")]
    return [Check("po_exceeded", title, "review", f"{context} That is {money(over)} too much.")]


def _check_prices(inv: Invoice, po: dict) -> list[Check]:
    """Compare unit prices. A total can look fine while one price is inflated."""
    high, unmatched, matched = [], [], 0
    for item in inv.line_items:
        line = max(po["lines"], key=lambda l: similarity(item.description, l["description"]), default=None)
        if line is None or similarity(item.description, line["description"]) < 0.6:
            unmatched.append(item.description)
            continue
        matched += 1
        if item.unit_price and item.unit_price > line["unit_price"] * (1 + PRICE_TOLERANCE):
            high.append(f"\"{item.description}\" costs {money(item.unit_price)}, "
                        f"but we agreed {money(line['unit_price'])}")
    if high:
        return [Check("price_high", "Unit prices", "review", "; ".join(high) + ".")]
    if unmatched:
        # Vendors often bundle lines, so this alone doesn't stop a payment.
        return [Check("lines_differ", "Unit prices", "info",
                      f"Worded differently from the PO: {', '.join(unmatched)}.")]
    if matched:
        return [Check("prices_ok", "Unit prices", "pass", f"{count(matched, 'line')} compared with the PO. No price is higher than agreed.")]
    return []


# --------------------------------------------------------------- decision

SEVERITY = {"pass": 0, "info": 0, "review": 1, "reject": 2}

# When several things are wrong, the riskiest one leads the explanation.
PRIORITY = ["duplicate", "vendor_blocked", "bank_changed", "vendor_name_mismatch", "vendor_tax_mismatch",
            "duplicate_changed", "duplicate_possible", "vendor_unknown", "po_exceeded", "price_high"]


# Approving these by mistake means fraud or paying twice, so the reviewer must
# confirm each warning. Everything else needs only a note.
RISK_WARNINGS = {
    "bank_changed": "The money would go to a bank account we don't recognise.",
    "vendor_name_mismatch": "This may not be the vendor it claims to be.",
    "vendor_tax_mismatch": "This may not be the vendor it claims to be.",
    "duplicate_changed": "An invoice with this number is already in the system. You could pay twice.",
    "duplicate_possible": "A matching invoice is already in the system. You could pay twice.",
}


def risk_warnings(issues: list[dict]) -> list[str]:
    found = [RISK_WARNINGS[i["code"]] for i in issues if i["code"] in RISK_WARNINGS]
    return list(dict.fromkeys(found))  # no repeats


def decide(inv: Invoice | None, checks: list[Check], vendor: dict | None, po: dict | None) -> dict:
    worst = max((SEVERITY[c.status] for c in checks), default=1)
    decision = ["approve", "review", "reject"][worst]
    issues = [c for c in checks if SEVERITY[c.status] > 0]
    issues.sort(key=lambda c: (-SEVERITY[c.status],
                               PRIORITY.index(c.code) if c.code in PRIORITY else len(PRIORITY)))

    if decision == "approve":
        headline = "Approved for payment"
        reason = (f"{vendor['name']} is an approved vendor, the numbers add up, and "
                  f"{money(inv.net)} fits within {po['number']}.")
        next_step = f"Pay {money(inv.total)} to the account on file, ending {vendor['bank_last4']}."
    else:
        lead = issues[0]
        headline = _HEADLINES.get(lead.code, "Needs a person to check")
        reason = lead.detail
        next_step = _NEXT_STEPS.get(
            lead.code, "Check the flagged items, then approve or reject the invoice.")

    return {
        "decision": decision, "headline": headline, "reason": reason, "next_step": next_step,
        "issues": [c.to_dict() for c in issues],
        "email": _draft_email(inv, issues[0], vendor, po) if issues else None,
    }


_HEADLINES = {
    "duplicate": "Duplicate invoice",
    "vendor_blocked": "Vendor is blocked",
    "bank_changed": "Bank details don't match",
    "vendor_unknown": "Vendor not approved",
    "duplicate_changed": "Possible corrected invoice",
    "duplicate_possible": "Possible duplicate",
    "po_exceeded": "More than the PO allows",
    "price_high": "Price is higher than agreed",
    "po_inferred": "Confirm the purchase order",
    "po_missing": "No matching purchase order",
    "po_not_found": "Purchase order not found",
    "missing_fields": "Important details are missing",
    "arithmetic": "The numbers don't add up",
    "currency": "Billed in another currency",
    "wrong_document": "This isn't a payable invoice",
    "future_date": "The date is in the future",
    "old_invoice": "More than a year old",
    "po_wrong_vendor": "PO belongs to another vendor",
    "po_closed": "Purchase order is closed",
    "vendor_name_mismatch": "Vendor name and tax ID don't match",
    "vendor_tax_mismatch": "Tax ID doesn't match our record",
    "not_in_text": "Some values may be misread",
    "unreadable": "Hard to read",
    "bad_total": "The total isn't payable",
    "not_read": "Couldn't read this invoice",
}

_NEXT_STEPS = {
    "duplicate": "Don't pay it. Tell the vendor the original is already in our system.",
    "vendor_blocked": "Don't pay it. Send it to procurement.",
    "bank_changed": "Call the vendor on the phone number we already have. Don't use contact details from the invoice.",
    "vendor_unknown": "Ask procurement whether this vendor should be onboarded.",
    "po_exceeded": "Ask the PO owner to raise the PO, or ask the vendor for a corrected invoice.",
    "price_high": "Ask the PO owner whether the new price was agreed.",
    "po_inferred": "Confirm the suggested purchase order with its owner, then approve.",
    "missing_fields": "Ask the vendor for a complete invoice.",
    "arithmetic": "Ask the vendor for a corrected invoice.",
    "currency": "Ask the PO owner whether this currency was agreed, and at what rate.",
    "wrong_document": "Don't pay it. If it is a credit note, take it off what we owe this vendor.",
    "future_date": "Ask the vendor to confirm the invoice date.",
    "po_wrong_vendor": "Ask the vendor for the correct PO number.",
    "po_not_found": "Ask the vendor for the correct PO number.",
    "po_missing": "Ask the vendor or the buyer which purchase order this belongs to.",
    "duplicate_changed": "Ask the vendor whether this replaces the earlier invoice before paying anything.",
    "vendor_tax_mismatch": "Confirm the tax ID with procurement. Someone may be using this vendor's name.",
    "not_read": "Try again shortly, or process this invoice by hand.",
}


def _draft_email(inv: Invoice | None, issue: Check, vendor: dict | None, po: dict | None) -> dict | None:
    """A ready-to-edit message. Nothing is ever sent automatically."""
    if issue.code == "not_read":
        return None
    number = (inv.invoice_number if inv else None) or "(no number)"
    who = vendor["name"] if vendor else (inv.vendor_name if inv else None) or "the vendor"

    if issue.code == "bank_changed":
        return {"to": vendor["email"],
                "subject": "Please expect a call about your bank details",
                "body": f"Hello,\n\nWe're holding invoice {number} while we confirm your bank details. "
                        "We'll call you on the phone number we already have on file. "
                        "Please don't send bank details by email.\n\nAccounts Payable"}
    if issue.code in {"po_exceeded", "price_high", "po_inferred", "po_closed"} and po:
        return {"to": po["buyer_email"],
                "subject": f"Please check invoice {number} from {who}",
                "body": f"Hi {po['buyer']},\n\nInvoice {number} from {who} is on hold.\n\n{issue.detail}\n\n"
                        f"Can you confirm how we should handle it against {po['number']}?\n\nAccounts Payable"}
    if issue.code in {"vendor_unknown", "vendor_blocked", "vendor_name_mismatch", "vendor_tax_mismatch"}:
        return {"to": "procurement@halden.example",
                "subject": f"Vendor question: {who}",
                "body": f"Hello,\n\nWe received invoice {number} from {who}.\n\n{issue.detail}\n\n"
                        "Please advise before we take any action.\n\nAccounts Payable"}
    return {"to": vendor["email"] if vendor else "",
            "subject": f"Question about invoice {number}",
            "body": f"Hello,\n\nWe can't process invoice {number} yet.\n\n{issue.detail}\n\n"
                    "Please reply with a correction, or let us know if you think this is a mistake.\n\nAccounts Payable"}
