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
from domain.corrections import require_not_recalculating
from domain.features import from_record
from domain.reference import latest_revision_id, prior_samples
from domain.traces import get_trace

router = APIRouter(tags=["Roast grading"])
ROASTERY_ZONE = ZoneInfo("Asia/Shanghai")
SCORE_FIELDS = ("batch_code,job_id,predicted_class,confidence,balanced_accuracy,evidence,"
                "scored_at,calibration_revision_id,recalculating")


def read_score(conn, code: str):
    row = conn.execute(f"SELECT {SCORE_FIELDS} FROM roast_scores WHERE batch_code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "A finished score is required")
    if row["recalculating"]:
        raise DomainError(409, "The score basis was corrected; recalculation has not completed")
    return row


def training_set(conn, batch):
    day = batch["roasted_at"].astimezone(ROASTERY_ZONE).date()
    return prior_samples(conn, batch["blend_code"], batch["roaster"], day)


def archive_score(conn, code: str):
    """Move the current score into the immutable history before it is superseded."""
    previous = conn.execute("""
        INSERT INTO roast_score_history(
            batch_code,sequence,job_id,calibration_revision_id,predicted_class,
            confidence,balanced_accuracy,evidence
        )
        SELECT batch_code,
               COALESCE((SELECT max(sequence) FROM roast_score_history WHERE batch_code=%s), 0) + 1,
               job_id,calibration_revision_id,predicted_class,confidence,balanced_accuracy,evidence
        FROM roast_scores WHERE batch_code=%s
        RETURNING sequence
        """, (code, code)).fetchone()
    return previous["sequence"] if previous else None


@router.post("/roasts/{code}/grade", status_code=202)
def request_grade(code: str, _actor=Depends(allow("admin", "operator"))):
    with transaction() as conn:
        batch = get_batch(conn, code, lock=True)
        get_trace(conn, code)
        existing = conn.execute(
            "SELECT recalculating FROM roast_scores WHERE batch_code=%s FOR UPDATE", (code,)
        ).fetchone()
        if existing:
            require_not_recalculating(conn, code)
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


@router.get("/roasts/{code}/score/history")
def score_history(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        get_batch(conn, code)
        return {"items": conn.execute("""
            SELECT h.history_id,h.sequence,h.job_id,h.calibration_revision_id,
                   v.reference_code,v.version AS cup_version,
                   h.predicted_class,h.confidence,h.balanced_accuracy,h.superseded_at
            FROM roast_score_history h
            LEFT JOIN cup_reference_revisions v ON v.revision_id=h.calibration_revision_id
            WHERE h.batch_code=%s ORDER BY h.sequence
            """, (code,)).fetchall()}


def _persist_score(conn, code: str, job_id: int, result: dict, revision_id: int | None, *, recalc: bool):
    if recalc:
        archive_score(conn, code)
        conn.execute("""
            UPDATE roast_scores
            SET job_id=%s,predicted_class=%s,confidence=%s,balanced_accuracy=%s,
                evidence=%s,scored_at=now(),calibration_revision_id=%s,recalculating=false
            WHERE batch_code=%s
            """, (job_id, result["predicted_class"], result["confidence"],
                  result["balanced_accuracy"], Jsonb(result["evidence"]), revision_id, code),
        )
    else:
        conn.execute("""
            INSERT INTO roast_scores(batch_code,job_id,predicted_class,confidence,balanced_accuracy,
                                     evidence,calibration_revision_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            """, (code, job_id, result["predicted_class"], result["confidence"],
                  result["balanced_accuracy"], Jsonb(result["evidence"]), revision_id),
        )


def run_grade(conn, code: str, *, recalc: bool = False):
    # Sealed probes and historical records are append-only. A correction invalidates the
    # basis; any late job computed from the old reference is discarded rather than sealed.
    batch = get_batch(conn, code, lock=True)
    if recalc:
        score = conn.execute(
            "SELECT recalculating FROM roast_scores WHERE batch_code=%s FOR UPDATE", (code,)
        ).fetchone()
        if score is None:
            raise DomainError(409, "No score exists for this roast to recalculate")
        if not score["recalculating"]:
            raise DomainError(409, "The cupping recalculation for this roast already completed")
    else:
        invalid = conn.execute(
            "SELECT 1 FROM roast_scores WHERE batch_code=%s", (code,)
        ).fetchone()
        if invalid is not None:
            # A correction landed while this job was queued: the old-basis result is void.
            raise DomainError(409, "The cupping basis changed before this score was sealed")

    trace = get_trace(conn, code)
    inputs = training_set(conn, batch)
    result = train_and_grade(inputs, from_record(trace))
    job_kind = "recalc_roast" if recalc else "roast_profile"
    job = conn.execute("""
        SELECT id FROM jobs WHERE kind=%s AND payload->>'batch_code'=%s AND status='queued'
        ORDER BY id DESC LIMIT 1
        """, (job_kind, code)).fetchone()
    if job is None:
        raise DomainError(409, "No queued job matches this scoring attempt")

    # Stamp every provenance record with the corrected cupping version actually used.
    result["evidence"]["cup_reference_versions"] = sorted((
        {"reference_code": code_, "version": version}
        for code_, version in {row["reference_code"]: row["cup_version"] for row in inputs}.items()
    ), key=lambda item: item["reference_code"])
    _persist_score(conn, code, job["id"], result, latest_revision_id(conn), recalc=recalc)
    return {"batch_code": code, "recalculated": recalc, **result}
