"""Immutable probe capture preserves exactly what was graded."""
from fastapi import APIRouter, Depends
from psycopg.types.json import Jsonb

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain.batches import get_batch
from domain.contracts import TraceIn
from domain.features import extract

router = APIRouter(tags=["Probe trace"])
FIELDS = """
batch_code,probe_file,first_crack_seconds,drop_seconds,drop_celsius,development_percent,
final_rise_celsius_per_min,mean_exhaust_celsius,points,recorded_at
"""


def get_trace(conn, code: str):
    trace = conn.execute(f"SELECT {FIELDS},recorded_by FROM roast_traces WHERE batch_code=%s", (code,)).fetchone()
    if trace is None:
        raise DomainError(404, "Probe trace not recorded")
    return trace


@router.get("/roasts/{code}/trace")
def read_trace(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        row = get_trace(conn, code)
        row.pop("recorded_by")
        return row


@router.post("/roasts/{code}/trace", status_code=201)
def seal_trace(code: str, body: TraceIn, actor=Depends(allow("operator", "admin"))):
    measurements = extract(body)
    with transaction() as conn:
        get_batch(conn, code, lock=True)
        current = conn.execute("SELECT 1 FROM roast_traces WHERE batch_code=%s", (code,)).fetchone()
        if current:
            raise DomainError(409, "A sealed probe trace already exists for this roast")
        return conn.execute(f"""
            INSERT INTO roast_traces(
                batch_code,probe_file,first_crack_seconds,drop_seconds,drop_celsius,development_percent,
                final_rise_celsius_per_min,mean_exhaust_celsius,points,recorded_by
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {FIELDS}
            """, (code, body.probe_file, body.first_crack_seconds, *measurements.row(),
                  Jsonb([point.model_dump() for point in body.points]), actor["id"])
        ).fetchone()
