import asyncio
from contextlib import asynccontextmanager
from contextlib import suppress
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database import SessionLocal, ensure_database_schema
from app.models import Sheet, SyncJob
from app.realtime import manager
from app.routes import access, ai, automations, forms, health, scopes, sheets, state, ws
from app.services.automations import run_due_scheduled_automations
from app.services.databricks_sync import claim_next_sync_job, complete_sync_job
from app.services.forms import cleanup_legacy_form_timestamp_columns
from app.services.databricks_state import (
    flush_databricks_state_if_dirty,
    mark_databricks_state_dirty,
    pull_latest_databricks_state_snapshot,
    restore_latest_databricks_state,
    restore_databricks_state_if_empty,
    should_snapshot_request,
)

settings = get_settings()
static_dir = Path(__file__).parent / "static"
logger = logging.getLogger(__name__)
state_flush_task: asyncio.Task[None] | None = None


def _cleanup_legacy_form_columns() -> int:
    with SessionLocal() as db:
        removed_by_sheet = cleanup_legacy_form_timestamp_columns(db)
        if not removed_by_sheet:
            return 0
        db.commit()
        return sum(len(column_ids) for column_ids in removed_by_sheet.values())


def _sync_event(job_id: str, sheet_id: str, sync_status: str | None, message: str | None = None) -> dict[str, str | None]:
    return {
        "job_id": job_id,
        "sheet_id": sheet_id,
        "sync_status": sync_status,
        "message": message,
    }


def _claim_pending_sync_job() -> dict[str, str | None] | None:
    with SessionLocal() as db:
        job = claim_next_sync_job(db)
        if job is None:
            return None
        sheet = db.get(Sheet, job.sheet_id)
        return _sync_event(
            job.id,
            job.sheet_id,
            sheet.sync_status if sheet else job.status,
            job.message,
        )


def _finish_claimed_sync_job(job_id: str) -> dict[str, str | None] | None:
    with SessionLocal() as db:
        sync_job = db.get(SyncJob, job_id)
        if sync_job is None:
            return None
        sync_job = complete_sync_job(db, sync_job)
        sheet = db.get(Sheet, sync_job.sheet_id)
        return _sync_event(
            sync_job.id,
            sync_job.sheet_id,
            sheet.sync_status if sheet else sync_job.status,
            sync_job.message,
        )


async def _sync_worker_loop() -> None:
    poll_seconds = max(1, settings.sync_poll_seconds)
    while True:
        try:
            max_jobs = max(1, settings.smartpage_sync_max_jobs_per_tick)
            for _index in range(max_jobs):
                claimed = await asyncio.to_thread(_claim_pending_sync_job)
                if claimed is None:
                    break
                sheet_id = claimed["sheet_id"]
                if sheet_id:
                    await manager.broadcast(
                        sheet_id,
                        {
                            "type": "sync.status",
                            "sync_status": claimed["sync_status"],
                            "message": claimed["message"],
                        },
                    )
                if claimed["sync_status"] != "syncing" or not claimed["job_id"]:
                    break
                result = await asyncio.to_thread(_finish_claimed_sync_job, claimed["job_id"])
                if result is None:
                    break
                sheet_id = result["sheet_id"]
                if sheet_id:
                    await manager.broadcast(
                        sheet_id,
                        {
                            "type": "sync.status",
                            "sync_status": result["sync_status"],
                            "message": result["message"],
                        },
                    )
                if result["sync_status"] == "waiting":
                    break
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("SmartPage sync worker failed while processing a pending job.")
        await asyncio.sleep(poll_seconds)


async def _state_worker_loop() -> None:
    poll_seconds = max(1, settings.smartpage_state_push_seconds)
    while True:
        try:
            await asyncio.to_thread(pull_latest_databricks_state_snapshot)
            await asyncio.to_thread(flush_databricks_state_if_dirty)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("SmartPage live state worker failed.")
        await asyncio.sleep(poll_seconds)


def _run_due_automations() -> list[dict[str, str | None]]:
    with SessionLocal() as db:
        runs = run_due_scheduled_automations(db)
        payloads = [
            {
                "sheet_id": run.sheet_id,
                "automation_id": run.rule_id,
                "run_id": run.id,
                "status": run.status,
                "message": run.message,
            }
            for run in runs
        ]
        if runs:
            db.commit()
        return payloads


async def _automation_worker_loop() -> None:
    poll_seconds = max(10, settings.smartpage_automation_schedule_seconds)
    while True:
        try:
            payloads = await asyncio.to_thread(_run_due_automations)
            if payloads:
                mark_databricks_state_dirty()
            for payload in payloads:
                sheet_id = payload.get("sheet_id")
                if sheet_id:
                    await manager.broadcast(sheet_id, {"type": "automation.runs", **payload})
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("SmartPage automation worker failed while running scheduled rules.")
        await asyncio.sleep(poll_seconds)


async def _state_flush_soon() -> None:
    try:
        await asyncio.sleep(max(0.1, settings.smartpage_state_flush_delay_seconds))
        await asyncio.to_thread(flush_databricks_state_if_dirty)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("SmartPage fast live-state flush failed.")


def _schedule_state_flush_soon() -> None:
    if not settings.smartpage_state_sync_enabled:
        return
    global state_flush_task
    if state_flush_task is not None and not state_flush_task.done():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    state_flush_task = loop.create_task(_state_flush_soon())


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    if settings.smartpage_auto_create_db:
        ensure_database_schema()
    if settings.smartpage_force_state_restore_on_start:
        restore_latest_databricks_state()
    else:
        restore_databricks_state_if_empty()
    removed_legacy_form_columns = _cleanup_legacy_form_columns()
    if removed_legacy_form_columns:
        logger.info(
            "Removed %s legacy form timestamp column(s); row/submission timestamps remain authoritative.",
            removed_legacy_form_columns,
        )
        mark_databricks_state_dirty()
    sync_worker = None
    state_worker = None
    automation_worker = None
    if settings.smartpage_state_sync_enabled:
        mark_databricks_state_dirty()
        state_worker = asyncio.create_task(_state_worker_loop())
    if settings.databricks_sync_enabled:
        sync_worker = asyncio.create_task(_sync_worker_loop())
    if settings.smartpage_email_enabled:
        automation_worker = asyncio.create_task(_automation_worker_loop())
    try:
        yield
    finally:
        if sync_worker is not None:
            sync_worker.cancel()
            with suppress(asyncio.CancelledError):
                await sync_worker
        if state_worker is not None:
            state_worker.cancel()
            with suppress(asyncio.CancelledError):
                await state_worker
        if automation_worker is not None:
            automation_worker.cancel()
            with suppress(asyncio.CancelledError):
                await automation_worker
        if state_flush_task is not None:
            state_flush_task.cancel()
            with suppress(asyncio.CancelledError):
                await state_flush_task


app = FastAPI(title="SmartPage API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(access.router)
app.include_router(ai.router)
app.include_router(automations.router)
app.include_router(forms.router)
app.include_router(scopes.router)
app.include_router(sheets.router)
app.include_router(state.router)
app.include_router(ws.router)


@app.middleware("http")
async def databricks_state_snapshot_middleware(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    if should_snapshot_request(request.method, request.url.path, response.status_code):
        mark_databricks_state_dirty()
        _schedule_state_flush_soon()
    return response


if static_dir.exists():
    app.mount("/assets", StaticFiles(directory=static_dir), name="assets")


@app.get("/", include_in_schema=False)
def ui() -> FileResponse:
    return FileResponse(static_dir / "index.html")
