"""The web server: API routes plus the frontend files.

Run locally:  python -m uvicorn main:app --reload
Vercel finds the `app` variable in this file by itself.
"""

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

load_dotenv()  # must run before the backend reads its settings

from fastapi import FastAPI, File, HTTPException, Response, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from backend import extract, pipeline, rules, seed, store

ROOT = Path(__file__).parent


@asynccontextmanager
async def lifespan(_: FastAPI):
    store.setup()
    yield


app = FastAPI(title="Invoice Desk", lifespan=lifespan)


# --------------------------------------------------------------- processing

def _stream(filename: str, data: bytes) -> StreamingResponse:
    """Send each pipeline event as one line of JSON, the moment it happens."""
    run_id = store.create_run(filename, data)
    lines = (json.dumps(event, default=str) + "\n" for event in pipeline.process(run_id, filename, data))
    return StreamingResponse(lines, media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.post("/api/runs")
def upload_invoice(file: UploadFile = File(...)):
    data = file.file.read(extract.MAX_BYTES + 1)
    if len(data) > extract.MAX_BYTES:
        raise HTTPException(413, "The file is larger than 4 MB. Please upload a smaller PDF.")
    return _stream(Path(file.filename or "invoice.pdf").name[:120], data)


@app.post("/api/runs/sample/{sample_id}")
def run_sample(sample_id: str):
    sample = next((s for s in seed.SAMPLES if s["id"] == sample_id), None)
    if sample is None:
        raise HTTPException(404, "That sample doesn't exist.")
    return _stream(Path(sample["file"]).name, (ROOT / "samples" / sample["file"]).read_bytes())


# --------------------------------------------------------------- history

@app.get("/api/runs")
def list_runs():
    return store.list_runs()


def _run_or_404(run_id: str) -> dict:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(404, "That run doesn't exist. The demo data may have been reset.")
    return run


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    return _run_or_404(run_id)


@app.get("/api/runs/{run_id}/pdf")
def get_pdf(run_id: str):
    pdf = store.get_pdf(run_id)
    if pdf is None:
        raise HTTPException(404, "That file doesn't exist.")
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": "inline; filename=invoice.pdf", "X-Content-Type-Options": "nosniff"})


class Review(BaseModel):
    action: Literal["approve", "reject"]
    note: str = Field(max_length=500)
    reviewer: str = Field(max_length=60)
    confirm_risk: bool = False

    @field_validator("note")
    @classmethod
    def note_required(cls, value: str) -> str:
        if len(value.strip()) < 3:
            raise ValueError("Please add a short note explaining your decision.")
        return value.strip()

    @field_validator("reviewer")
    @classmethod
    def reviewer_required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Please add your name, so the record shows who decided.")
        return value.strip()


@app.post("/api/runs/{run_id}/review")
def review_run(run_id: str, body: Review):
    try:
        return pipeline.review(run_id, body.action, body.note, body.reviewer, body.confirm_risk)
    except LookupError:
        raise HTTPException(404, "That run doesn't exist.")
    except pipeline.ReviewError as error:
        raise HTTPException(409, str(error))


# --------------------------------------------------------------- reference data

@app.get("/api/samples")
def samples():
    return seed.SAMPLES


@app.get("/api/reference")
def reference():
    with store.engine.connect() as conn:
        return {"vendors": store.get_vendors(conn), "purchase_orders": store.get_purchase_orders(conn),
                "ledger": [{k: v for k, v in row.items() if k != "file_hash"} for row in store.get_ledger(conn)]}


@app.get("/api/health")
def health():
    return {
        "ai_ready": extract.ai_configured(), "models": extract.model_names(),
        "history_saved": store.IS_PERSISTENT,
        "policy": {"tolerance_percent": rules.TOLERANCE_PERCENT, "tolerance_max": rules.TOLERANCE_MAX},
    }


@app.post("/api/reset")
def reset():
    store.reset()
    return {"ok": True}


# Last, so it never hides an API route.
app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
