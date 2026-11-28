"""Recipe registry, batch intake and an activity ledger for the roastery."""
from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain.contracts import BatchIn, BlendIn, Machine

router = APIRouter(tags=["Roast batches"])

BATCH_VIEW = """
SELECT b.code,b.blend_code,blends.display_name AS blend_name,b.roaster,b.roasted_at,b.green_weight_g,
       CASE WHEN s.recalculating THEN 'recalculating'
            WHEN d.decision='release' THEN 'released'
            WHEN d.decision='hold' THEN 'held'
            WHEN s.batch_code IS NOT NULL THEN 'scored'
            WHEN t.batch_code IS NOT NULL THEN 'trace_logged'
            ELSE 'registered' END AS state,
       s.recalculating AS score_recalculating,
       s.calibration_revision_id AS score_calibration_revision
FROM roast_batches b
JOIN blends ON blends.code=b.blend_code
LEFT JOIN roast_traces t ON t.batch_code=b.code
LEFT JOIN roast_scores s ON s.batch_code=b.code
LEFT JOIN roast_dispositions d ON d.batch_code=b.code
"""


def get_batch(conn, code, *, lock=False):
    query = "SELECT * FROM roast_batches WHERE code=%s"
    row = conn.execute(query + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Roast batch not found")
    return row


@router.get("/blends")
def blends(_actor=Depends(allow())):
    with transaction() as conn:
        return {"items": conn.execute("SELECT * FROM blends ORDER BY code").fetchall()}


@router.post("/blends", status_code=201)
def register_blend(body: BlendIn, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return conn.execute("""
            INSERT INTO blends(code,display_name,base_origin,accent_origin,accent_percent)
            VALUES (%s,%s,%s,%s,%s) RETURNING *
            """, (body.code, body.display_name, body.base_origin, body.accent_origin, body.accent_percent)
        ).fetchone()


@router.get("/roasts")
def roast_list(roaster: Machine | None = None, limit: int = Query(20, ge=1, le=100), _actor=Depends(allow())):
    with transaction() as conn:
        return {"items": conn.execute(BATCH_VIEW + """
            WHERE (%s::text IS NULL OR b.roaster=%s)
            ORDER BY b.roasted_at DESC, b.code LIMIT %s
            """, (roaster, roaster, limit)).fetchall()}


@router.get("/roasts/{code}")
def roast_detail(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        row = conn.execute(BATCH_VIEW + " WHERE b.code=%s", (code,)).fetchone()
        if row is None:
            raise DomainError(404, "Roast batch not found")
        return row


@router.post("/roasts", status_code=201)
def register_roast(body: BatchIn, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        row = conn.execute("""
            INSERT INTO roast_batches(code,blend_code,roaster,roasted_at,green_weight_g,registered_by)
            VALUES (%s,%s,%s,%s,%s,%s)
            RETURNING code,blend_code,roaster,roasted_at,green_weight_g
            """, (body.code, body.blend_code, body.roaster, body.roasted_at, body.green_weight_g, actor["id"])
        ).fetchone()
        return {**row, "state": "registered"}
