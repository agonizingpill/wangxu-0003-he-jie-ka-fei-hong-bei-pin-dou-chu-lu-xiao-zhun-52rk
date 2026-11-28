"""Sign the actual handoff, after consulting the independently scored roast."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain.batches import get_batch
from domain.classifier import MIN_RELEASE_CONFIDENCE
from domain.contracts import CupClass, Decision, DispositionIn
from domain.scoring import read_score

router = APIRouter(tags=["Roast disposition"])
INSERT_TICKET_FIELDS = ("ticket_id,batch_code,blind_code,decision,service_destination,"
                        "note,signed_at,score_job_id")
TICKET_FIELDS = ("d.ticket_id,d.batch_code,d.blind_code,d.decision,d.service_destination,"
                 "d.note,d.signed_at,d.score_job_id")


def check_release(score, cup):
    if cup["cup_class"] != CupClass.BALANCED:
        raise DomainError(409, "A flagged blind cup may only be held for review")
    if score["predicted_class"] != CupClass.BALANCED:
        raise DomainError(409, "Model and blind cup disagree; hold the batch for review")
    if not score["evidence"]["meets_validation_threshold"]:
        raise DomainError(409, "Historical validation is below the release threshold")
    if score["confidence"] < MIN_RELEASE_CONFIDENCE:
        raise DomainError(409, "Roast classification confidence is below the release threshold")


@router.post("/roasts/{code}/disposition", status_code=201)
def sign(code: str, body: DispositionIn, actor=Depends(allow("admin"))):
    with transaction() as conn:
        get_batch(conn, code, lock=True)
        # read_score rejects roasts whose basis is under recalculation, so both new
        # releases and holds pause until the corrected score passes.
        score = read_score(conn, code)
        cup = conn.execute("""
            SELECT code,cup_class FROM blind_cups WHERE batch_code=%s AND completed_at IS NOT NULL
            """, (code,)).fetchone()
        if cup is None:
            raise DomainError(409, "An independently signed blind cup is required")
        if body.decision == Decision.RELEASE:
            check_release(score, cup)
        return conn.execute(f"""
            INSERT INTO roast_dispositions(
                batch_code,blind_code,decision,service_destination,note,signed_by,score_job_id
            ) VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING {INSERT_TICKET_FIELDS}
            """, (code, cup["code"], body.decision.value, body.service_destination,
                  body.note, actor["id"], score["job_id"])
        ).fetchone()


@router.get("/roasts/{code}/disposition")
def ticket(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        row = conn.execute(f"""
            SELECT {TICKET_FIELDS},
                   s.recalculating AS basis_recalculating,
                   s.calibration_revision_id
            FROM roast_dispositions d
            JOIN roast_scores s ON s.batch_code=d.batch_code
            WHERE d.batch_code=%s
            """, (code,)).fetchone()
        if row is None:
            raise DomainError(404, "A signed disposition has not arrived")
        # A signed ticket keeps the score basis it relied on; while recalculation is open
        # the same ticket is temporarily withheld from store pickup.
        row["pickup_status"] = "suspended" if row.pop("basis_recalculating") else "active"
        return row


@router.get("/service-loadout")
def loadout(_actor=Depends(allow())):
    with transaction() as conn:
        return {"released": conn.execute("""
            SELECT d.ticket_id,d.batch_code,d.service_destination,d.signed_at,
                   b.blend_code,b.green_weight_g
            FROM roast_dispositions d
            JOIN roast_batches b ON b.code=d.batch_code
            JOIN roast_scores s ON s.batch_code=d.batch_code
            WHERE d.decision='release' AND s.recalculating=false
            ORDER BY d.signed_at DESC, d.ticket_id DESC LIMIT 30
            """).fetchall()}
