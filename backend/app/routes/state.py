from typing import Any

from fastapi import APIRouter, Query

from app.services.databricks_state import pull_latest_databricks_state_snapshot

router = APIRouter(prefix="/api/state", tags=["state"])


@router.get("/pull")
def pull_state(force: bool = Query(default=False)) -> dict[str, Any]:
    return pull_latest_databricks_state_snapshot(force=force)
