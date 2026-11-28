"""Stage one durable scoring job per sealed roast and expose its provenance."""
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from psycopg.types.json import Jsonb

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from core.jobs import enqueue
from domain.batches import get_batch
from domain.classifier import MIN_SAMPLE_DAYS, train_and_grade
from domain.features import from_record
from domain.reference import prior_samples
from domain.traces import get_trace

router = APIRouter(tags=["Roast grading"])
ROASTERY_ZONE = ZoneInfo("Asia/Shanghai")
SCORE_FIELDS = "batch_code,job_id,predicted_class,confidence,balanced_accuracy,evidence,scored_at"


def read_score(conn, code: str):
    row = conn.execute(f"SELECT {SCORE_FIELDS} FROM roast_scores WHERE batch_code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "A finished score is required")
    return row


def training_set(conn, batch):
    day = batch["roasted_at"].astimezone(ROASTERY_ZONE).date()
    return prior_samples(conn, batch["blend_code"], batch["roaster"], day)


@router.post("/roasts/{code}/grade", status_code=202)
def request_grade(code: str, _actor=Depends(allow("admin", "operator"))):
    with transaction() as conn:
        batch = get_batch(conn, code, lock=True)
        get_trace(conn, code)
        existing = conn.execute("SELECT 1 FROM roast_scores WHERE batch_code=%s", (code,)).fetchone()
        if existing:
            raise DomainError(409, "This roast already has a sealed model score")
        queued = conn.execute("""
            SELECT id,kind,status FROM jobs WHERE kind='roast_profile'
            AND payload->>'batch_code'=%s AND status='queued'
            """, (code,)).fetchone()
        if queued:
            return queued
        samples = training_set(conn, batch)
        if len({row["roast_day"] for row in samples}) < MIN_SAMPLE_DAYS:
            raise DomainError(409, "No sufficient prior roast days for this recipe and drum")
        return enqueue(conn, "roast_profile", {"batch_code": code})


@router.get("/roasts/{code}/score")
def grade_detail(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return read_score(conn, code)


def run_grade(conn, code: str):
    # Sealed probes and historical records are append-only. A committed score fixes this result.
    batch = get_batch(conn, code, lock=True)
    trace = get_trace(conn, code)
    inputs = training_set(conn, batch)
    result = train_and_grade(inputs, from_record(trace))
    job = conn.execute("""
        SELECT id FROM jobs WHERE kind='roast_profile' AND payload->>'batch_code'=%s AND status='queued'
        """, (code,)).fetchone()
    conn.execute("""
        INSERT INTO roast_scores(batch_code,job_id,predicted_class,confidence,balanced_accuracy,evidence)
        VALUES (%s,%s,%s,%s,%s,%s)
        """, (code, job["id"], result["predicted_class"], result["confidence"],
              result["balanced_accuracy"], Jsonb(result["evidence"])),
    )
    return {"batch_code": code, **result}
