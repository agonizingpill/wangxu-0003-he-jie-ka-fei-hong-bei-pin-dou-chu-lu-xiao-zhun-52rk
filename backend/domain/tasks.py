"""Dispatch an asynchronous roast grade from the reusable worker."""
from core.errors import DomainError
from domain.scoring import run_grade


def run(conn, kind, payload):
    if kind == "roast_profile":
        return run_grade(conn, payload["batch_code"])
    if kind == "recalc_roast":
        return run_grade(conn, payload["batch_code"], recalc=True)
    raise DomainError(422, f"Unsupported roastery task {kind}")
