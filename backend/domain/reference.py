"""Historical cup references scoped to a recipe, drum and prior roast days."""
from datetime import date

from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.contracts import Machine, ReferenceIn
from domain.features import extract

router = APIRouter(prefix="/calibration", tags=["Historical calibration"])


def add_reference(conn, body: ReferenceIn, *, seed=False):
    policy = "ON CONFLICT DO NOTHING" if seed else ""
    return conn.execute(f"""
        INSERT INTO calibration_roasts(
            reference_code,blend_code,roaster,roast_day,probe_file,cup_class,
            drop_seconds,drop_celsius,development_percent,final_rise_celsius_per_min,mean_exhaust_celsius
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) {policy}
        RETURNING reference_code,blend_code,roaster,roast_day,cup_class
        """, (body.reference_code, body.blend_code, body.roaster, body.roast_day, body.probe_file,
              body.cup_class.value, *extract(body).row())
    ).fetchone()


def prior_samples(conn, blend: str, roaster: str, day: date):
    # cup_class is overwritten by the latest accepted revision, so scoring always
    # trains against the corrected cupping basis.
    return conn.execute("""
        SELECT r.reference_code,r.blend_code,r.roaster,r.roast_day,r.probe_file,
               COALESCE(v.cup_class, r.cup_class) AS cup_class,
               r.drop_seconds,r.drop_celsius,r.development_percent,
               r.final_rise_celsius_per_min,r.mean_exhaust_celsius,
               COALESCE(v.version, 0) AS cup_version,
               r.current_revision_id
        FROM calibration_roasts r
        LEFT JOIN LATERAL (
            SELECT cup_class, version
            FROM cup_reference_revisions v
            WHERE v.reference_code = r.reference_code
            ORDER BY v.version DESC LIMIT 1
        ) v ON TRUE
        WHERE r.blend_code=%s AND r.roaster=%s AND r.roast_day<%s
        ORDER BY r.roast_day DESC,r.reference_code LIMIT 300
        """, (blend, roaster, day)).fetchall()


def latest_revision_id(conn) -> int | None:
    return conn.execute("SELECT max(revision_id) AS revision_id FROM cup_reference_revisions").fetchone()["revision_id"]


@router.post("/references", status_code=201)
def log_reference(body: ReferenceIn, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_reference(conn, body)


@router.get("/coverage")
def coverage(blend_code: str, roaster: Machine, _actor=Depends(allow())):
    with transaction() as conn:
        days = conn.execute("""
            SELECT r.roast_day,
                   COALESCE(v.cup_class, r.cup_class) AS cup_class,
                   count(*) AS observations
            FROM calibration_roasts r
            LEFT JOIN LATERAL (
                SELECT cup_class FROM cup_reference_revisions v
                WHERE v.reference_code = r.reference_code
                ORDER BY v.version DESC LIMIT 1
            ) v ON TRUE
            WHERE r.blend_code=%s AND r.roaster=%s
            GROUP BY r.roast_day, COALESCE(v.cup_class, r.cup_class)
            ORDER BY r.roast_day DESC, cup_class
            """, (blend_code, roaster)).fetchall()
        return {"blend_code": blend_code, "roaster": roaster, "coverage": days}
