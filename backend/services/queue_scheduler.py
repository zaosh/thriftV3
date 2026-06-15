"""
Queue scheduler — Phase B nightly sweep + temp image cleanup.

This is a first-class service wired into main.py lifespan (I-14).
It runs as a background asyncio task alongside the API server.

Schedules:
  Phase B sweep: once per day at PHASE_B_SCHEDULE_HOUR (UTC).
    Enqueues cv_phase_b + fashion_attributes jobs for sold organic items
    that have not yet completed Phase B analysis.
  Temp cleanup:  every 15 minutes.
    Removes temp image files older than 15 minutes.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from config import settings

logger = logging.getLogger(__name__)

_scheduler_task: Optional[asyncio.Task] = None


# ── Core sweep functions (testable without the scheduler loop) ─────────────────

async def run_phase_b_sweep(db: AsyncSession) -> int:
    """
    Enqueue cv_phase_b and fashion_attributes jobs for all sold organic items
    (is_exchange_item=False) that haven't completed Phase B CV analysis.

    Returns the count of items processed.
    Commits once after all enqueues so the jobs are visible atomically.
    """
    from models.item import Item, ItemStatus
    from models.job_queue import JobType
    from services.queue_service import enqueue

    result = await db.execute(
        select(Item).where(
            Item.cv_phase_b_complete == False,  # noqa: E712
            Item._status == ItemStatus.sold,
            Item.is_exchange_item == False,  # noqa: E712
            Item.image_path.is_not(None),
            Item.deleted_at.is_(None),
        )
    )
    items = result.scalars().all()

    count = 0
    for item in items:
        await enqueue(
            db,
            job_type=JobType.cv_phase_b,
            payload={"image_path": item.image_path},
            item_id=item.id,
            priority=9,
            max_attempts=3,
        )
        await enqueue(
            db,
            job_type=JobType.fashion_attributes,
            payload={"image_path": item.image_path},
            item_id=item.id,
            priority=9,
            max_attempts=3,
        )
        count += 1

    if count:
        await db.commit()
        logger.info("Phase B sweep: enqueued jobs for %d item(s)", count)
    return count


async def run_temp_cleanup() -> int:
    """
    Remove temp image files older than 15 minutes (TEMP_IMAGE_TTL_SECONDS).
    Returns the number of files removed.
    """
    import time

    temp_dir = Path(settings.IMAGE_STORAGE_PATH) / "temp"
    if not temp_dir.exists():
        return 0

    removed = 0
    cutoff = time.time() - settings.TEMP_IMAGE_TTL_SECONDS
    for f in temp_dir.glob("*.jpg"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
                removed += 1
        except OSError:
            pass

    if removed:
        logger.info("Temp cleanup: removed %d expired image file(s)", removed)
    return removed


# ── Schedule computation (testable in isolation) ──────────────────────────────


def compute_next_phase_b_fire(now: datetime, hour: Optional[int] = None) -> datetime:
    """
    Return the next UTC datetime the Phase B sweep is scheduled to fire,
    given the current time and PHASE_B_SCHEDULE_HOUR.

    Rules:
      - The sweep fires once per UTC calendar day at PHASE_B_SCHEDULE_HOUR:00.
      - If `now` is before that hour today, next fire is today at that hour.
      - If `now` is at or after that hour today, next fire is tomorrow at that hour.

    This pure function is the unit-testable contract for I-14: any change that
    breaks the schedule (firing every minute, never firing, ignoring the env var)
    will break a deterministic assertion against this function.
    """
    schedule_hour = hour if hour is not None else settings.PHASE_B_SCHEDULE_HOUR
    if not 0 <= schedule_hour <= 23:
        raise ValueError(f"PHASE_B_SCHEDULE_HOUR must be 0–23, got {schedule_hour}")

    today_fire = now.replace(
        hour=schedule_hour, minute=0, second=0, microsecond=0
    )
    if now < today_fire:
        return today_fire
    return today_fire + timedelta(days=1)


# ── Scheduler loop ─────────────────────────────────────────────────────────────

async def _scheduler_loop() -> None:
    """
    Background loop that fires:
    - Nightly Phase B sweep at PHASE_B_SCHEDULE_HOUR (UTC) — once per calendar day.
    - Temp cleanup every 15 minutes.

    Uses its own DB engine (separate connection pool from the API).
    """
    engine = create_async_engine(
        settings.DATABASE_URL,
        pool_size=2,
        max_overflow=2,
        pool_pre_ping=True,
    )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    last_cleanup_quarter: int = -1
    next_phase_b_fire = compute_next_phase_b_fire(datetime.now(timezone.utc))

    logger.info(
        "Queue scheduler started — next Phase B at %s (PHASE_B_SCHEDULE_HOUR=%02d), "
        "temp cleanup every 15 min",
        next_phase_b_fire.isoformat(),
        settings.PHASE_B_SCHEDULE_HOUR,
    )

    try:
        while True:
            now = datetime.now(timezone.utc)

            # Temp cleanup fires in a new 15-minute window
            current_quarter = (now.hour * 60 + now.minute) // 15
            if current_quarter != last_cleanup_quarter:
                last_cleanup_quarter = current_quarter
                try:
                    await run_temp_cleanup()
                except Exception as exc:
                    logger.error("Temp cleanup error: %s", exc)

            # Phase B sweep fires when we cross the next scheduled boundary
            if now >= next_phase_b_fire:
                try:
                    async with factory() as db:
                        n = await run_phase_b_sweep(db)
                    logger.info("Phase B nightly sweep complete — %d item(s) processed", n)
                except Exception as exc:
                    logger.error("Phase B sweep error: %s", exc)
                finally:
                    next_phase_b_fire = compute_next_phase_b_fire(
                        datetime.now(timezone.utc)
                    )
                    logger.info(
                        "Next Phase B sweep scheduled for %s",
                        next_phase_b_fire.isoformat(),
                    )

            await asyncio.sleep(60)
    except asyncio.CancelledError:
        logger.info("Queue scheduler stopped")
    finally:
        await engine.dispose()


# ── Lifecycle helpers ──────────────────────────────────────────────────────────

def start_scheduler() -> asyncio.Task:
    """
    Start the scheduler background task.
    Called from main.py lifespan on startup.
    Returns the Task so the caller can cancel it on shutdown.
    """
    global _scheduler_task
    _scheduler_task = asyncio.create_task(_scheduler_loop(), name="queue_scheduler")
    return _scheduler_task


def stop_scheduler() -> None:
    """Cancel the scheduler task. Called from main.py lifespan on shutdown."""
    global _scheduler_task
    if _scheduler_task and not _scheduler_task.done():
        _scheduler_task.cancel()
