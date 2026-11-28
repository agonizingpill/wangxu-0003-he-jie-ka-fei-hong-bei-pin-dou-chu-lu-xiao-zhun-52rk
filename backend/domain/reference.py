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
    return conn.execute("""
        SELECT * FROM calibration_roasts
        WHERE blend_code=%s AND roaster=%s AND roast_day<%s
        ORDER BY roast_day DESC,reference_code LIMIT 300
        """, (blend, roaster, day)).fetchall()


@router.post("/references", status_code=201)
def log_reference(body: ReferenceIn, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_reference(conn, body)


@router.get("/coverage")
def coverage(blend_code: str, roaster: Machine, _actor=Depends(allow())):
    with transaction() as conn:
        days = conn.execute("""
            SELECT roast_day,cup_class,count(*) AS observations
            FROM calibration_roasts WHERE blend_code=%s AND roaster=%s
            GROUP BY roast_day,cup_class ORDER BY roast_day DESC,cup_class
            """, (blend_code, roaster)).fetchall()
        return {"blend_code": blend_code, "roaster": roaster, "coverage": days}
