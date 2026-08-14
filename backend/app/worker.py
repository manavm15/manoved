import argparse
import time

from app.config import get_settings
from app.database import SessionLocal
from app.services.databricks_sync import run_next_sync_job


def run_once() -> bool:
    with SessionLocal() as db:
        job = run_next_sync_job(db)
        return job is not None


def main() -> None:
    parser = argparse.ArgumentParser(description="SmartPage Databricks sync worker")
    parser.add_argument("--once", action="store_true", help="Process one pending sync job and exit.")
    args = parser.parse_args()

    settings = get_settings()
    while True:
        did_work = run_once()
        if args.once:
            return
        if not did_work:
            time.sleep(settings.sync_poll_seconds)


if __name__ == "__main__":
    main()
