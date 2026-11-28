"""Correct a mistaken historical cupping record and recalculate affected roasts.

A correction is append-only: the original cupping row is never overwritten, every
version is retained, and only the latest accepted revision feeds the training set.
Scored roasts of the same blend and drum roasted after the reference day lose their
score basis and are recalculated from the corrected archive.
"""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from core.jobs import enqueue
from domain.batches import get_batch
from domain.contracts import CorrectionIn

router = APIRouter(prefix="/calibration", tags=["Cupping corrections"])


def get_reference(conn, code: str, *, lock: bool = False):
    row = conn.execute(
        "SELECT * FROM calibration_roasts WHERE reference_code=%s"
        + (" FOR UPDATE" if lock else ""),
        (code,),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Calibration reference not found")
    return row


def current_class(conn, reference_code: str) -> str:
    return conn.execute("""
        SELECT COALESCE((
            SELECT cup_class FROM cup_reference_revisions
            WHERE reference_code=%s ORDER BY version DESC LIMIT 1
        ), (SELECT cup_class FROM calibration_roasts WHERE reference_code=%s)) AS cup_class
        """, (reference_code, reference_code)).fetchone()["cup_class"]


def is_recalculating(conn, code: str) -> bool:
    row = conn.execute(
        "SELECT recalculating FROM roast_scores WHERE batch_code=%s", (code,)
    ).fetchone()
    return bool(row and row["recalculating"])


def require_not_recalculating(conn, code: str):
    if is_recalculating(conn, code):
        raise DomainError(409, "This roast is being recalculated after a cupping correction")


def recalc_job(conn, code: str):
    return conn.execute("""
        SELECT j.id,j.status,j.error,j.created_at,j.completed_at
        FROM jobs j
        WHERE j.kind='recalc_roast' AND j.payload->>'batch_code'=%s
        ORDER BY j.id DESC LIMIT 1
        """, (code,)).fetchone()


def queued_recalc_job(conn, code: str):
    return conn.execute("""
        SELECT id FROM jobs WHERE kind='recalc_roast'
        AND payload->>'batch_code'=%s AND status='queued'
        ORDER BY id DESC LIMIT 1
        """, (code,)).fetchone()


def affected_batch_codes(conn, reference) -> list[str]:
    return [row["code"] for row in conn.execute("""
        SELECT b.code
        FROM roast_batches b
        JOIN roast_scores s ON s.batch_code = b.code
        WHERE b.blend_code=%s AND b.roaster=%s
          AND (b.roasted_at AT TIME ZONE 'Asia/Shanghai')::date > %s
        ORDER BY b.roasted_at, b.code
        """, (reference["blend_code"], reference["roaster"], reference["roast_day"])).fetchall()]


@router.post("/references/{code}/corrections", status_code=202)
def correct_reference(code: str, body: CorrectionIn, actor=Depends(allow("admin"))):
    with transaction() as conn:
        reference = get_reference(conn, code, lock=True)
        previous = current_class(conn, code)
        if body.corrected_class.value == previous:
            raise DomainError(409, "The corrected cupping class is identical to the current one")

        version = conn.execute(
            "SELECT COALESCE(max(version), 0) + 1 AS next_version "
            "FROM cup_reference_revisions WHERE reference_code=%s",
            (code,),
        ).fetchone()["next_version"]
        revision = conn.execute("""
            INSERT INTO cup_reference_revisions(reference_code,version,cup_class,reason,corrected_by)
            VALUES (%s,%s,%s,%s,%s) RETURNING revision_id,version
            """, (code, version, body.corrected_class.value, body.reason, actor["id"]),
        ).fetchone()

        targets = affected_batch_codes(conn, reference)
        correction = conn.execute("""
            INSERT INTO calibration_corrections(
                reference_code,revision_id,previous_class,corrected_class,reason,
                affected_batches,corrected_by
            ) VALUES (%s,%s,%s,%s,%s,%s,%s)
            RETURNING correction_id,reference_code,previous_class,corrected_class,
                      affected_batches,created_at
            """, (code, revision["revision_id"], previous, body.corrected_class.value,
                  body.reason, len(targets), actor["id"]),
        ).fetchone()
        conn.execute(
            "UPDATE calibration_roasts SET current_revision_id=%s WHERE reference_code=%s",
            (revision["revision_id"], code),
        )

        jobs = []
        for batch_code in targets:
            # The score basis is invalid immediately; signing and loadout pause until recalculation passes.
            conn.execute(
                "UPDATE roast_scores SET recalculating=true WHERE batch_code=%s", (batch_code,)
            )
            # A second correction can land while the first recalculation is still queued.
            # The pending job already trains on the latest archive, so reuse it instead of
            # violating the one-waiting-recalc partial unique index.
            pending = queued_recalc_job(conn, batch_code)
            job = pending or enqueue(conn, "recalc_roast", {
                "batch_code": batch_code,
                "correction_id": correction["correction_id"],
                "reference_code": code,
            })
            jobs.append(job)
        return {
            **correction,
            "revision": revision,
            "recalculation_jobs": [{"batch_code": batch, "job_id": job["id"]}
                                   for batch, job in zip(targets, jobs)],
        }


@router.post("/roasts/{code}/recalculation", status_code=202)
def retry_recalculation(code: str, _actor=Depends(allow("admin", "operator"))):
    with transaction() as conn:
        get_batch(conn, code, lock=True)
        score = conn.execute(
            "SELECT recalculating FROM roast_scores WHERE batch_code=%s FOR UPDATE", (code,)
        ).fetchone()
        if score is None:
            raise DomainError(404, "A finished score is required")
        if not score["recalculating"]:
            raise DomainError(409, "This roast has no pending cupping recalculation")
        queued = conn.execute("""
            SELECT 1 FROM jobs WHERE kind='recalc_roast'
            AND payload->>'batch_code'=%s AND status='queued'
            """, (code,)).fetchone()
        if queued:
            raise DomainError(409, "A recalculation job is already queued for this roast")
        last = recalc_job(conn, code)
        if last is None or last["status"] != "failed":
            raise DomainError(409, "Only a failed recalculation can be retried")
        last_payload = conn.execute(
            "SELECT payload FROM jobs WHERE id=%s", (last["id"],)
        ).fetchone()["payload"]
        job = enqueue(conn, "recalc_roast", {
            "batch_code": code,
            "correction_id": last_payload.get("correction_id"),
            "retry_of": last["id"],
        })
        return {"batch_code": code, "job_id": job["id"], "retried_job_id": last["id"]}


@router.get("/roasts/{code}/recalculation")
def recalculation_status(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        get_batch(conn, code)
        score = conn.execute(
            "SELECT recalculating,calibration_revision_id FROM roast_scores WHERE batch_code=%s",
            (code,),
        ).fetchone()
        if score is None:
            raise DomainError(404, "A finished score is required")
        return {
            "batch_code": code,
            "recalculating": score["recalculating"],
            "calibration_revision_id": score["calibration_revision_id"],
            "latest_job": recalc_job(conn, code),
        }


@router.get("/references/{code}/corrections")
def correction_history(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        get_reference(conn, code)
        return {"items": conn.execute("""
            SELECT c.correction_id,c.reference_code,c.revision_id,v.version,
                   c.previous_class,c.corrected_class,c.reason,c.affected_batches,
                   c.corrected_by,c.created_at
            FROM calibration_corrections c
            JOIN cup_reference_revisions v ON v.revision_id=c.revision_id
            WHERE c.reference_code=%s
            ORDER BY c.correction_id
            """, (code,)).fetchall()}
