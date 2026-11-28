"""Register the roastery's business modules with the API service."""
from fastapi import APIRouter

from domain import batches, dispatch, panel, reference, scoring, traces

router = APIRouter()
for module in (batches, traces, reference, scoring, panel, dispatch):
    router.include_router(module.router)
