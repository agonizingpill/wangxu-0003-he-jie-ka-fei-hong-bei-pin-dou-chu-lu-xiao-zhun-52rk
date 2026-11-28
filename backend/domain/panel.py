"""Assign a blind cup and separate the panel assessor from roast operators."""
from secrets import token_hex

from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain.batches import get_batch
from domain.contracts import CupIn
from domain.corrections import require_not_recalculating
from domain.scoring import read_score
from domain.traces import get_trace

router = APIRouter(tags=["Blind panel"])
PANEL_ROLES = ("admin", "operator")


def get_cup(conn, code):
    row = conn.execute("SELECT * FROM blind_cups WHERE code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Blind packet not found")
    return row


@router.post("/roasts/{batch_code}/panel-packet", status_code=201)
def issue_packet(batch_code: str, actor=Depends(allow(*PANEL_ROLES))):
    with transaction() as conn:
        get_batch(conn, batch_code, lock=True)
        require_not_recalculating(conn, batch_code)
        read_score(conn, batch_code)
        if conn.execute("SELECT 1 FROM blind_cups WHERE batch_code=%s", (batch_code,)).fetchone():
            raise DomainError(409, "A blind packet already exists for this roast")
        blind_code = "CUP-" + token_hex(5).upper()
        return conn.execute("""
            INSERT INTO blind_cups(code,batch_code,issued_by) VALUES (%s,%s,%s)
            RETURNING code,issued_at
            """, (blind_code, batch_code, actor["id"]),
        ).fetchone()


@router.get("/blind-panel/{code}")
def panel_card(code: str, _actor=Depends(allow(*PANEL_ROLES))):
    with transaction() as conn:
        row = get_cup(conn, code)
        return {"code": row["code"], "issued_at": row["issued_at"],
                "state": "complete" if row["completed_at"] else "pending",
                "cup_class": row["cup_class"], "sensory_notes": row["sensory_notes"]}


@router.post("/blind-panel/{code}/result")
def finish_cup(code: str, body: CupIn, actor=Depends(allow(*PANEL_ROLES))):
    with transaction() as conn:
        packet = get_cup(conn, code)
        batch = get_batch(conn, packet["batch_code"], lock=True)
        trace = get_trace(conn, batch["code"])
        if actor["id"] in {batch["registered_by"], trace["recorded_by"], packet["issued_by"]}:
            raise DomainError(409, "Cup independently of roast intake, trace capture and packet issuance")
        signed = conn.execute("""
            UPDATE blind_cups SET assessor_id=%s,cup_class=%s,sensory_notes=%s,completed_at=now()
            WHERE code=%s AND completed_at IS NULL RETURNING code,cup_class,sensory_notes,completed_at
            """, (actor["id"], body.cup_class.value, body.sensory_notes, code),
        ).fetchone()
        if signed is None:
            raise DomainError(409, "The blind result is already signed")
        return signed
