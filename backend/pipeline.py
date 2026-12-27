"""Runs one invoice through all seven stages and reports progress as it goes.

process() is a generator: each `yield` is an event sent straight to the
browser, which is how the live run view works.
"""

import hashlib
import logging
import time
from datetime import date, datetime, timezone

from . import extract, rules, store
from .models import Check, Invoice, count, money

log = logging.getLogger("invoice-desk")

STAGES = [
    ("intake", "Open the file"),
    ("extract", "Read the invoice"),
    ("validate", "Check the details"),
    ("vendor", "Verify the vendor"),
    ("duplicate", "Look for duplicates"),
    ("po", "Match the purchase order"),
    ("decision", "Make the decision"),
]
TITLES = dict(STAGES)
RUN_STATUS = {"approve": "approved", "review": "held", "reject": "rejected"}


def _stage(stage_id: str, started: float, summary: str, checks: list[Check] = ()) -> dict:
    """Describe a finished stage. Its status is that of its most serious check."""
    worst = max((c.status for c in checks), key=lambda s: rules.SEVERITY[s], default="pass")
    return {
        "id": stage_id, "title": TITLES[stage_id], "summary": summary,
        "status": worst if rules.SEVERITY[worst] else "pass",
        "ms": round((time.perf_counter() - started) * 1000),
        "checks": [c.to_dict() for c in checks],
    }


def process(run_id: str, filename: str, data: bytes):
    stages: list[dict] = []

    def finish(stage: dict) -> dict:
        stages.append(stage)
        return {"type": "stage_done", "stage": stage}

    def start(stage_id: str) -> dict:
        return {"type": "stage_start", "id": stage_id}

    yield {"type": "run", "id": run_id, "filename": filename,
           "stages": [{"id": i, "title": t} for i, t in STAGES]}

    try:
        # 1. Open the file
        yield start("intake")
        clock = time.perf_counter()
        pdf = extract.open_pdf(data)
        kind = "scanned image" if pdf.is_scan else "digital PDF"
        yield finish(_stage("intake", clock, f"{count(pdf.pages, 'page')}, {kind}"))

        # 2. Read the invoice
        yield start("extract")
        clock = time.perf_counter()
        invoice, reader, problems = _read(pdf)
        notes = [Check("reader_note", "Reader", "info", p) for p in problems]
        if invoice is None:
            yield finish(_stage("extract", clock, "Couldn't read this document", notes + [_NOT_READ]))
        else:
            summary = f"Read by {reader}. Found {count(len(invoice.line_items), 'line item')}."
            yield finish(_stage("extract", clock, summary, notes))
            yield {"type": "invoice", "invoice": invoice.model_dump(mode="json")}

        # 3 to 7. Apply the rules and save, as one step nobody else can interrupt
        rule_stages, run = _decide_and_save(run_id, stages, pdf, invoice, reader)
        for stage in rule_stages:
            yield start(stage["id"])
            yield {"type": "stage_done", "stage": stage}
        yield {"type": "result", "run": run}

    except extract.BadFile as error:
        yield _fail(run_id, stages, str(error))
    except Exception:
        log.exception("Run %s failed", run_id)
        yield _fail(run_id, stages, "Something went wrong on our side. Please run it again.")


_NOT_READ = Check("not_read", "Reading", "review",
                  "The document couldn't be read automatically, so nothing was checked.")


def _read(pdf: extract.PdfFile) -> tuple[Invoice | None, str | None, list[str]]:
    invoice, model, problems = extract.read_with_ai(pdf)
    if invoice:
        return invoice, model, problems
    invoice = extract.read_from_text(pdf)
    if invoice:
        return invoice, "the backup text reader", problems
    return None, None, problems + ["The backup reader can't read scans."]


def _decide_and_save(run_id, stages, pdf, invoice, reader) -> tuple[list[dict], dict]:
    file_hash = hashlib.sha256(pdf.data).hexdigest()
    new: list[dict] = []
    vendor, match = None, rules.PoMatch()

    with store.exclusive() as conn:
        checks: list[Check] = []
        if invoice is None:
            checks.append(_NOT_READ)
        else:
            clock = time.perf_counter()
            found = rules.check_document(invoice, pdf.text, pdf.is_scan, date.today())
            new.append(_stage("validate", clock, _count(found), found))
            checks += found

            clock = time.perf_counter()
            vendor, found = rules.check_vendor(invoice, store.get_vendors(conn))
            new.append(_stage("vendor", clock, vendor["name"] if vendor else "No approved vendor found", found))
            checks += found

            clock = time.perf_counter()
            found = rules.check_duplicate(invoice, vendor, store.get_ledger(conn), file_hash)
            clear = all(rules.SEVERITY[c.status] == 0 for c in found)
            new.append(_stage("duplicate", clock, "No duplicate found" if clear else "Possible duplicate found", found))
            checks += found

            clock = time.perf_counter()
            match = rules.match_po(invoice, vendor, store.get_purchase_orders(conn))
            summary = "No purchase order matched"
            if match.po:
                summary = f"{match.po['number']}{' (suggested)' if match.inferred else ''}"
            new.append(_stage("po", clock, summary, match.checks))
            checks += match.checks

        clock = time.perf_counter()
        result = rules.decide(invoice, checks, vendor, match.po)
        final = _stage("decision", clock, result["headline"])
        final["status"] = {"approve": "pass"}.get(result["decision"], result["decision"])
        new.append(final)

        status = RUN_STATUS[result["decision"]]
        payload = {
            "stages": stages + new, "reader": reader, "is_scan": pdf.is_scan,
            "invoice": invoice.model_dump(mode="json") if invoice else None,
            "vendor_id": vendor["id"] if vendor else None,
            "po_number": match.po["number"] if match.po else None,
            "po_inferred": match.inferred, "result": result, "review": None,
        }
        saved = store.save_run(
            conn, run_id, status=status, headline=result["headline"], data=payload,
            high_risk=int(bool(rules.risk_warnings(result["issues"]))),
            vendor=vendor["name"] if vendor else (invoice.vendor_name if invoice else None),
            invoice_number=invoice.invoice_number if invoice else None,
            total=invoice.total if invoice else None,
        )
        if saved and status != "rejected" and invoice and invoice.total is not None:
            store.add_to_ledger(
                conn, run_id=run_id, vendor_id=payload["vendor_id"], invoice_number=invoice.invoice_number,
                invoice_date=str(invoice.invoice_date or ""), total=invoice.total, net=invoice.net,
                po_number=payload["po_number"], file_hash=file_hash, state=status,
            )
        run = store.get_run(run_id, conn)
    if run is None:
        raise RuntimeError("The demo data was reset during this run")
    return new, run


def _count(checks: list[Check]) -> str:
    issues = sum(1 for c in checks if rules.SEVERITY[c.status] > 0)
    return "All details check out" if not issues else f"{count(issues, 'problem')} found"


def _fail(run_id: str, stages: list[dict], message: str) -> dict:
    try:
        with store.engine.begin() as conn:
            store.save_run(conn, run_id, status="failed", headline=message,
                           data={"stages": stages, "error": message})
    except Exception:
        log.exception("Couldn't save the failure of run %s", run_id)
    return {"type": "error", "message": message}


# --------------------------------------------------------------- human review

class ReviewError(Exception):
    """The reviewer's action isn't possible. The message is shown to them."""


def review(run_id: str, action: str, note: str, reviewer: str, confirm_risk: bool = False) -> dict:
    """A person approves or rejects a held invoice. Their name and note are kept with it."""
    with store.exclusive() as conn:
        run = store.get_run(run_id, conn)
        if run is None:
            raise LookupError
        if run["status"] != "held":
            raise ReviewError(f"This invoice is already {run['status']}.")

        data = run["data"]
        effect = "Nothing will be paid."
        if action == "approve":
            invoice = data.get("invoice")
            if not invoice or not invoice.get("total") or invoice["total"] <= 0:
                raise ReviewError("There is no valid total to pay, so this can't be approved. "
                                  "Reject it and ask for a new invoice.")
            if run["risks"] and not confirm_risk:
                raise ReviewError("Please confirm that you have checked the risk before approving.")
            store.set_ledger_state(conn, run_id, "approved")
            effect = f"{money(run['total'])} approved."
            po = next((p for p in store.get_purchase_orders(conn) if p["number"] == data["po_number"]), None)
            if po:
                effect += f" {po['number']} now has {money(po['remaining'])} left."
        else:
            store.remove_from_ledger(conn, run_id)

        data["review"] = {"action": action, "note": note, "by": reviewer, "effect": effect,
                          "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        store.save_run(conn, run_id, status="approved" if action == "approve" else "rejected",
                       data=data, reviewer=reviewer, note=note)
        return store.get_run(run_id, conn)
