"""Run with:  python -m pytest

The AI is switched off here, so tests are free, fast and repeatable. Digital
samples go through the backup reader. The scan uses a stand-in AI answer.
"""

import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tempfile.mkdtemp()) / 'test.db'}"
os.environ["GEMINI_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from backend import extract, rules, store  # noqa: E402
from backend.models import Invoice, LineItem  # noqa: E402
from scripts.extra_samples import EXTRA  # noqa: E402
from main import app  # noqa: E402

BY = {"reviewer": "Test Person"}

SCAN = {
    "vendor_name": "Harbor Print Co.", "vendor_tax_id": "04-2876153", "invoice_number": "HP-3306",
    "invoice_date": "2026-12-09", "total": 2340.0, "subtotal": 2340.0, "bank_account_last4": "5530",
    "line_items": [{"description": "Product catalogs, 48 pages", "quantity": 600, "unit_price": 3.9, "amount": 2340.0}],
}


@pytest.fixture
def client():
    with TestClient(app) as c:
        store.reset()
        yield c


def events(response):
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]


def sample(client, name):
    last = events(client.post(f"/api/runs/sample/{name}"))[-1]
    assert last["type"] == "result", last
    return last["run"]


def codes(run):
    return [i["code"] for i in run["data"]["result"]["issues"]]


def make_invoice(**changes):
    values = dict(vendor_name="Brightline Office Supply", invoice_number="X-1", invoice_date="2026-12-01",
                  po_number="PO-4501", total=1000.0, bank_account_last4="4417")
    return Invoice(**{**values, **changes})


# ------------------------------------------------- the demo scenarios

def test_happy_path(client):
    run = sample(client, "happy")
    assert run["status"] == "approved", codes(run)
    assert run["total"] == 5224.50 and run["invoice_number"] == "BL-20418"
    assert [s["id"] for s in run["data"]["stages"]] == [
        "intake", "extract", "validate", "vendor", "duplicate", "po", "decision"]


def test_split_po_depends_on_what_was_billed_before(client):
    assert sample(client, "split-ok")["status"] == "approved"
    third = sample(client, "split-over")
    assert third["status"] == "held" and codes(third) == ["po_exceeded"]
    assert "$3,000.00 too much" in third["data"]["result"]["reason"]


def test_disguised_duplicate(client):
    run = sample(client, "duplicate")
    assert run["status"] == "rejected" and codes(run) == ["duplicate"]


def test_changed_bank_account(client):
    run = sample(client, "bank")
    assert run["status"] == "held" and codes(run) == ["bank_changed"]


def test_scan_suggests_the_right_po(client, monkeypatch):
    monkeypatch.setattr(extract, "read_with_ai", lambda pdf: (Invoice(**SCAN), "test-model", []))
    run = sample(client, "scan")
    assert run["status"] == "held" and codes(run) == ["po_inferred"]
    assert run["data"]["po_number"] == "PO-4504"
    done = client.post(f"/api/runs/{run['id']}/review", json={**BY, "action": "approve", "note": "Confirmed"}).json()
    assert done["status"] == "approved" and "$0.00 left" in done["data"]["review"]["effect"]


def test_scan_without_ai_is_held_not_crashed(client):
    run = sample(client, "scan")
    assert run["status"] == "held" and codes(run) == ["not_read"]
    reply = client.post(f"/api/runs/{run['id']}/review", json={**BY, "action": "approve", "note": "ok then"})
    assert reply.status_code == 409


# ------------------------------------------------- duplicates and numbers

def test_same_file_twice(client):
    sample(client, "happy")
    assert codes(sample(client, "happy"))[0] == "duplicate"


@pytest.mark.parametrize("number", ["IL-7731", "il 7731", "IL-7731-A", "IL7731 COPY", "IL-7731 Rev2", "IL-7731 revised"])
def test_disguised_numbers_look_the_same(number):
    assert rules.canonical_number(number) == "IL7731"


@pytest.mark.parametrize("number", ["IL-7732", "IL-7731-2", "IL-77310"])
def test_genuinely_different_numbers_stay_different(number):
    assert rules.canonical_number(number) != "IL7731"


def test_monthly_bill_for_same_amount_is_not_a_duplicate():
    old = [{"file_hash": "a", "vendor_id": "V-01", "invoice_number": "X-1", "invoice_date": "2026-11-01", "total": 1000.0}]
    found = rules.check_duplicate(make_invoice(invoice_number="X-2"), {"id": "V-01"}, old, "b")
    assert found[0].code == "duplicate_none"


def test_same_number_new_amount_goes_to_a_person():
    old = [{"file_hash": "a", "vendor_id": "V-01", "invoice_number": "X-1", "invoice_date": "2026-11-01", "total": 900.0}]
    assert rules.check_duplicate(make_invoice(), {"id": "V-01"}, old, "b")[0].code == "duplicate_changed"


# ------------------------------------------------- document rules

def statuses(invoice, text="", scan=True):
    return {c.code: c.status for c in rules.check_document(invoice, text, scan, date(2026, 12, 27))}


def test_missing_fields_are_flagged():
    assert statuses(make_invoice(invoice_number=None, total=None))["missing_fields"] == "review"


def test_wrong_arithmetic_is_flagged():
    lines = [LineItem(description="Chair", quantity=2, unit_price=100, amount=200)]
    assert statuses(make_invoice(line_items=lines, subtotal=200, tax=10, total=250))["arithmetic"] == "review"


def test_tax_included_in_prices_is_accepted():
    lines = [LineItem(description="Chair", quantity=1, unit_price=110, amount=110)]
    assert "arithmetic_ok" in statuses(make_invoice(line_items=lines, tax=10, total=110))


def test_ai_misread_total_is_caught():
    assert statuses(make_invoice(total=9000.0), "Invoice X-1 Total $1,000.00", scan=False)["not_in_text"] == "review"
    assert "in_text" in statuses(make_invoice(), "Invoice X-1 Total $1,000.00", scan=False)


def test_foreign_currency_future_date_and_credit_note():
    found = statuses(make_invoice(currency="EUR", invoice_date="2027-06-01", document_type="credit_note"))
    assert {"currency", "future_date", "wrong_document"} <= set(found)


# ------------------------------------------------- vendor and PO rules

def reference(client):
    return client.get("/api/reference").json()


def test_vendor_rules(client):
    vendors = reference(client)["vendors"]
    code = lambda **c: [x.code for x in rules.check_vendor(make_invoice(**c), vendors)[1]]
    assert code(vendor_name="BRIGHTLINE OFFICE SUPPLY, INC.") == ["vendor_ok", "bank_ok"]
    assert code(vendor_name="Totally New Vendor") == ["vendor_unknown"]
    assert code(vendor_name="Quill & Crate Trading") == ["vendor_blocked"]
    assert "vendor_tax_mismatch" in code(vendor_tax_id="99-9999999")
    assert "vendor_name_mismatch" in code(vendor_name="Zeta Holdings", vendor_tax_id="36-4120987")


def test_po_rules(client):
    ref = reference(client)
    vendor = next(v for v in ref["vendors"] if v["id"] == "V-01")
    pos = ref["purchase_orders"]
    code = lambda **c: [x.code for x in rules.match_po(make_invoice(**c), vendor, pos).checks]
    assert "po_balance_ok" in code(total=4860.0)
    assert "po_within_tolerance" in code(total=4950.0)
    assert "po_exceeded" in code(total=4990.0)
    assert "po_not_found" in code(po_number="PO-9999")
    assert "po_wrong_vendor" in code(po_number="PO-4502")
    assert "price_high" in code(line_items=[LineItem(description="Ergonomic desk chair", unit_price=320)])


# ------------------------------------------------- files, API and safety

def upload(client, data, name="test.pdf"):
    return client.post("/api/runs", files={"file": (name, data, "application/pdf")})


@pytest.mark.parametrize("data, words", [(b"", "empty"), (b"hello", "isn't a PDF"), (b"%PDF-1.4 broken", "damaged")])
def test_bad_files_fail_clearly(client, data, words):
    last = events(upload(client, data))[-1]
    assert last["type"] == "error" and words in last["message"]
    assert client.get("/api/runs").json()[0]["status"] == "failed"


@pytest.mark.parametrize("spec", [s for s in EXTRA if not s.get("scan")], ids=lambda s: s["file"])
def test_extra_samples_without_ai(client, spec):
    last = events(upload(client, (ROOT / "samples" / spec["file"]).read_bytes(), spec["file"]))[-1]
    if spec["expect"] == "failed":
        assert last["type"] == "error" and "password protected" in last["message"]
        return
    assert last["run"]["status"] == spec["expect"], codes(last["run"])
    assert (spec["code"] in codes(last["run"])) if spec["code"] else not codes(last["run"])
    assert last["run"]["headline"] != "Needs a person to check"


def test_file_too_large(client):
    assert upload(client, b"%PDF-" + b"0" * extract.MAX_BYTES).status_code == 413


def test_review_rules(client):
    run = sample(client, "bank")
    url = f"/api/runs/{run['id']}/review"
    send = lambda **body: client.post(url, json={**BY, **body})
    assert send(action="approve", note=" ").status_code == 422
    assert send(action="reject", note="No name", reviewer=" ").status_code == 422
    assert send(action="reject", note="Fraud confirmed").json()["status"] == "rejected"
    assert send(action="approve", note="Changed my mind").status_code == 409
    assert client.post("/api/runs/nope/review", json={**BY, "action": "approve", "note": "hello"}).status_code == 404


def test_risky_approval_needs_confirmation(client):
    run = sample(client, "bank")
    assert run["risks"] and run["high_risk"] == 1
    url, body = f"/api/runs/{run['id']}/review", {**BY, "action": "approve", "note": "Called them"}
    refused = client.post(url, json=body)
    assert refused.status_code == 409 and "confirm" in refused.json()["detail"]
    assert client.post(url, json={**body, "confirm_risk": True}).json()["status"] == "approved"


def test_dashboard_keeps_the_original_reason(client):
    run = sample(client, "bank")
    client.post(f"/api/runs/{run['id']}/review", json={**BY, "action": "reject", "note": "Fake"})
    row = client.get("/api/runs").json()[0]
    assert (row["headline"], row["reviewer"], row["note"]) == ("Bank details don't match", "Test Person", "Fake")


def test_old_database_is_upgraded_without_losing_history(tmp_path, monkeypatch):
    engine = store.create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    data = {"result": {"headline": "Possible corrected invoice", "issues": [{"code": "duplicate_changed"}]},
            "review": {"action": "approve", "note": "Fine"}}
    with engine.begin() as conn:
        conn.execute(store.text("CREATE TABLE runs (id VARCHAR PRIMARY KEY, created_at VARCHAR, filename VARCHAR, "
                                "status VARCHAR, vendor VARCHAR, invoice_number VARCHAR, total NUMERIC, "
                                "headline VARCHAR, data TEXT, pdf BLOB)"))
        conn.execute(store.text("INSERT INTO runs VALUES ('a', '2026-12-27T10:00:00+00:00', 'x.pdf', 'approved', "
                                "'V', '1', 5, 'Approved by a reviewer', :data, NULL)"), {"data": json.dumps(data)})
    monkeypatch.setattr(store, "engine", engine)
    store.setup()
    store.setup()  # safe to run again
    row = store.list_runs()[0]
    assert (row["headline"], row["reviewer"], row["note"], row["high_risk"]) == (
        "Possible corrected invoice", "A reviewer", "Fine", 1)


def test_unknown_ids(client):
    assert client.get("/api/runs/nope").status_code == 404
    assert client.get("/api/runs/nope/pdf").status_code == 404
    assert client.post("/api/runs/sample/nope").status_code == 404


def test_simultaneous_uploads_cannot_both_be_paid(client):
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: sample(client, "happy")["status"], range(6)))
    assert results.count("approved") == 1 and results.count("rejected") == 5


# ------------------------------------------------- the AI client

def fake_gemini(monkeypatch, replies):
    calls = []

    def post(url, headers, json, timeout):
        calls.append(json["model"])
        return replies[len(calls) - 1]

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setenv("GEMINI_MODELS", "model-a,model-b")
    monkeypatch.setattr(extract, "OVERLOAD_PAUSE", 0)
    monkeypatch.setattr(extract.httpx, "post", post)
    return calls


def answer(value):
    return httpx.Response(200, json={"status": "completed", "steps": [
        {"type": "thought"}, {"type": "model_output", "content": [{"type": "text", "text": json.dumps(value)}]}]})


PDF = extract.PdfFile(b"%PDF-", 1, "")


def test_ai_moves_to_next_model_when_quota_runs_out(monkeypatch):
    calls = fake_gemini(monkeypatch, [httpx.Response(429), answer(SCAN)])
    invoice, model, problems = extract.read_with_ai(PDF)
    assert (invoice.invoice_number, model, calls) == ("HP-3306", "model-b", ["model-a", "model-b"])
    assert "quota" in problems[0]


def test_ai_recovers_from_a_brief_overload(monkeypatch):
    fake_gemini(monkeypatch, [httpx.Response(503), answer(SCAN)])
    invoice, _, problems = extract.read_with_ai(PDF)
    assert invoice.total == 2340.0 and "overloaded" in problems[0]


def test_only_the_last_four_account_digits_are_kept(monkeypatch):
    reply = {**SCAN, "bank_account_number": "0002 1884 5530"}
    del reply["bank_account_last4"]
    fake_gemini(monkeypatch, [answer(reply)])
    invoice = extract.read_with_ai(PDF)[0]
    assert invoice.bank_account_last4 == "5530" and "1884" not in invoice.model_dump_json()


def test_ai_bad_answers_and_bad_key(monkeypatch):
    fake_gemini(monkeypatch, [answer({"total": "lots"}), httpx.Response(503)])
    assert extract.read_with_ai(PDF)[0] is None
    calls = fake_gemini(monkeypatch, [httpx.Response(403)])
    assert extract.read_with_ai(PDF)[0] is None and len(calls) == 1
