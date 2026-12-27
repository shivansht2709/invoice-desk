"""Everything that touches the database.

Locally this is a SQLite file. Online it is Postgres (Neon), chosen by the
DATABASE_URL setting. The code is the same for both.
"""

import json
import os
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import (
    Column, Integer, LargeBinary, MetaData, Numeric, String, Table, Text,
    create_engine, delete, func, insert, inspect, select, text, update,
)
from sqlalchemy.pool import NullPool

from . import rules, seed

STUCK_AFTER = timedelta(minutes=6)  # longer than any run can last on Vercel


def _database_url() -> str:
    url = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "").strip()
    if url:
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url
    # On Vercel only /tmp is writable, and it is wiped regularly.
    folder = Path("/tmp") if os.getenv("VERCEL") else Path(__file__).parent.parent
    return f"sqlite:///{(folder / 'invoice-desk.db').as_posix()}"


URL = _database_url()
IS_POSTGRES = URL.startswith("postgresql")
IS_PERSISTENT = IS_POSTGRES or not os.getenv("VERCEL")

# prepare_threshold=None is required by Neon's pooled connections.
engine = (
    create_engine(URL, poolclass=NullPool, connect_args={"prepare_threshold": None, "connect_timeout": 15})
    if IS_POSTGRES else
    create_engine(URL, connect_args={"check_same_thread": False, "timeout": 15})
)

metadata = MetaData()
amount = lambda: Numeric(14, 2, asdecimal=False)

vendors = Table(
    "vendors", metadata,
    Column("id", String, primary_key=True), Column("name", String), Column("tax_id", String),
    Column("bank_last4", String), Column("status", String), Column("email", String),
)
purchase_orders = Table(
    "purchase_orders", metadata,
    Column("number", String, primary_key=True), Column("vendor_id", String), Column("amount", amount()),
    Column("issued", String), Column("status", String), Column("buyer", String),
    Column("buyer_email", String), Column("lines", Text),
)
# One row per uploaded invoice: the full audit trail, including the original PDF.
runs = Table(
    "runs", metadata,
    Column("id", String, primary_key=True), Column("created_at", String, index=True),
    Column("filename", String),
    Column("status", String),    # processing, approved, held, rejected, failed
    Column("vendor", String), Column("invoice_number", String), Column("total", amount()),
    Column("headline", String),  # why the process decided what it did. A reviewer never changes it.
    Column("data", Text), Column("pdf", LargeBinary),
    Column("reviewer", String), Column("note", String),  # empty unless a person decided
    Column("high_risk", Integer),                         # 1 = possible fraud or double payment
)
# Invoices that count: "approved" ones use up PO balance, "held" ones are waiting.
ledger = Table(
    "ledger", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True), Column("run_id", String, index=True),
    Column("vendor_id", String), Column("invoice_number", String), Column("invoice_date", String),
    Column("total", amount()), Column("net", amount()), Column("po_number", String),
    Column("file_hash", String), Column("state", String),
)

_local_lock = threading.Lock()


@contextmanager
def exclusive():
    """One transaction, one at a time.

    Without this, two invoices processed at the same moment could both see the
    same remaining PO balance and both be approved.
    """
    if IS_POSTGRES:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(450145)"))
            yield conn
    else:
        with _local_lock, engine.begin() as conn:
            yield conn


def _rows(conn, query) -> list[dict]:
    return [dict(row) for row in conn.execute(query).mappings()]


# --------------------------------------------------------------- setup

def _insert_seed(conn) -> None:
    conn.execute(insert(vendors), seed.VENDORS)
    conn.execute(insert(purchase_orders),
                 [{**po, "lines": json.dumps(po["lines"])} for po in seed.PURCHASE_ORDERS])
    conn.execute(insert(ledger), [{**old, "state": "approved"} for old in seed.PAST_INVOICES])


def _add_new_columns(conn) -> None:
    """Bring a database made by an earlier version up to date, keeping its history."""
    existing = {column["name"] for column in inspect(conn).get_columns("runs")}
    if "reviewer" in existing:
        return
    for name, kind in (("reviewer", "VARCHAR"), ("note", "VARCHAR"), ("high_risk", "INTEGER")):
        conn.execute(text(f"ALTER TABLE runs ADD COLUMN {name} {kind}"))
    for row in _rows(conn, select(runs.c.id, runs.c.data)):
        data = json.loads(row["data"] or "{}")
        result, review = data.get("result"), data.get("review")
        if not result:
            continue
        values = {"headline": result["headline"], "high_risk": int(bool(rules.risk_warnings(result["issues"])))}
        if review:
            values |= {"reviewer": review.get("by") or "A reviewer", "note": review["note"]}
        conn.execute(update(runs).where(runs.c.id == row["id"]).values(**values))


def setup() -> None:
    with exclusive() as conn:
        metadata.create_all(conn)
        _add_new_columns(conn)
        if conn.execute(select(func.count()).select_from(vendors)).scalar() == 0:
            _insert_seed(conn)


def reset() -> None:
    """Back to the starting data. Used between demo rehearsals."""
    with exclusive() as conn:
        for table in (runs, ledger, purchase_orders, vendors):
            conn.execute(delete(table))
        _insert_seed(conn)


# --------------------------------------------------------------- reading

def get_vendors(conn) -> list[dict]:
    return _rows(conn, select(vendors).order_by(vendors.c.name))


def get_ledger(conn) -> list[dict]:
    return _rows(conn, select(ledger).order_by(ledger.c.id))


def get_purchase_orders(conn) -> list[dict]:
    """Each PO with how much of it is still available."""
    billed = dict(conn.execute(
        select(ledger.c.po_number, func.sum(ledger.c.net))
        .where(ledger.c.state == "approved").group_by(ledger.c.po_number)
    ).all())
    orders = _rows(conn, select(purchase_orders).order_by(purchase_orders.c.number))
    for po in orders:
        po["lines"] = json.loads(po["lines"])
        po["billed"] = round(float(billed.get(po["number"]) or 0), 2)
        po["remaining"] = round(po["amount"] - po["billed"], 2)
    return orders


# --------------------------------------------------------------- runs

SUMMARY = [runs.c.id, runs.c.created_at, runs.c.filename, runs.c.status, runs.c.vendor,
           runs.c.invoice_number, runs.c.total, runs.c.headline,
           runs.c.reviewer, runs.c.note, runs.c.high_risk]


def _mark_interrupted(run: dict) -> dict:
    """If the server stopped mid-run, say so instead of showing 'processing' forever."""
    age = datetime.now(timezone.utc) - datetime.fromisoformat(run["created_at"])
    if run["status"] == "processing" and age > STUCK_AFTER:
        run["status"], run["headline"] = "failed", "Interrupted. Please run it again."
    return run


def create_run(filename: str, pdf: bytes) -> str:
    run_id = uuid.uuid4().hex[:12]
    with engine.begin() as conn:
        conn.execute(insert(runs).values(
            id=run_id, created_at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            filename=filename, status="processing", headline="Processing", data="{}", pdf=pdf,
        ))
    return run_id


def save_run(conn, run_id: str, **values) -> bool:
    """Returns False if the run no longer exists (someone reset the demo)."""
    if "data" in values:
        values["data"] = json.dumps(values["data"], default=str)
    return conn.execute(update(runs).where(runs.c.id == run_id).values(**values)).rowcount > 0


def list_runs(limit: int = 200) -> list[dict]:
    with engine.connect() as conn:
        found = _rows(conn, select(*SUMMARY).order_by(runs.c.created_at.desc()).limit(limit))
    return [_mark_interrupted(run) for run in found]


def get_run(run_id: str, conn=None) -> dict | None:
    query = select(*SUMMARY, runs.c.data).where(runs.c.id == run_id)
    if conn is not None:
        found = _rows(conn, query)
    else:
        with engine.connect() as own:
            found = _rows(own, query)
    if not found:
        return None
    run = _mark_interrupted(found[0])
    run["data"] = json.loads(run["data"])
    run["risks"] = rules.risk_warnings((run["data"].get("result") or {}).get("issues", []))
    return run


def get_pdf(run_id: str) -> bytes | None:
    with engine.connect() as conn:
        value = conn.execute(select(runs.c.pdf).where(runs.c.id == run_id)).scalar()
    return bytes(value) if value is not None else None


# --------------------------------------------------------------- ledger

def add_to_ledger(conn, **values) -> None:
    conn.execute(insert(ledger).values(**values))


def set_ledger_state(conn, run_id: str, state: str) -> None:
    conn.execute(update(ledger).where(ledger.c.run_id == run_id).values(state=state))


def remove_from_ledger(conn, run_id: str) -> None:
    conn.execute(delete(ledger).where(ledger.c.run_id == run_id))
