import asyncio
import logging
from datetime import datetime, timezone, timedelta
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool
from sqlalchemy.future import select
from celery_app import celery
from database import DATABASE_URL
from models import Giveaway

@celery.task(name="tasks.scheduled_tasks.check_expired_giveaways")
def check_expired_giveaways():
    asyncio.run(_check_expired_async())

@celery.task(name="tasks.scheduled_tasks.check_pending_giveaways")
def check_pending_giveaways():
    asyncio.run(_check_pending_async())

async def _check_expired_async():
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    SessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with SessionLocal() as db:
            now = datetime.now(timezone.utc)
            expired = (await db.execute(select(Giveaway).where(Giveaway.status == "active", Giveaway.end_date <= now))).scalars().all()
            for gw in expired:
                gw.status = "finalizing"
                gw.finalize_started_at = now
                await db.commit()
                celery.send_task("tasks.giveaway_tasks.task_finalize_giveaway", args=[gw.id])
    finally:
        await engine.dispose()

STUCK_FINALIZE_AFTER = timedelta(minutes=10)


@celery.task(name="tasks.scheduled_tasks.recover_stuck_finalizations")
def recover_stuck_finalizations():
    asyncio.run(_recover_stuck_async())


async def _recover_stuck_async():
    """Если воркер упал посреди подведения итогов, розыгрыш оставался в статусе
    "finalizing" навсегда. Раз в минуту находим такие (старше 10 минут) и запускаем заново.
    Повторный запуск безопасен: победители сохраняются одной транзакцией вместе со статусом
    "completed", а одновременный запуск двух задач исключает замок в Redis."""
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    SessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with SessionLocal() as db:
            now = datetime.now(timezone.utc)
            stuck = (await db.execute(select(Giveaway).where(Giveaway.status == "finalizing"))).scalars().all()
            for gw in stuck:
                started = gw.finalize_started_at
                if started is not None and started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                if started is None or now - started >= STUCK_FINALIZE_AFTER:
                    gw.finalize_started_at = now
                    await db.commit()
                    logging.warning(f"Restarting stuck finalization for giveaway {gw.id}")
                    celery.send_task("tasks.giveaway_tasks.task_finalize_giveaway", args=[gw.id])
    finally:
        await engine.dispose()


async def _check_pending_async():
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    SessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with SessionLocal() as db:
            now = datetime.now(timezone.utc)
            pending = (await db.execute(select(Giveaway).where(Giveaway.status == "pending", Giveaway.start_date <= now))).scalars().all()
            for gw in pending:
                gw.status = "active"
                await db.commit()
                celery.send_task("tasks.giveaway_tasks.task_publish_giveaway", args=[gw.id])
    finally:
        await engine.dispose()

@celery.task(name="tasks.scheduled_tasks.update_all_buttons")
def update_all_buttons():
    asyncio.run(_update_all_buttons_async())

async def _update_all_buttons_async():
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    SessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False)
    try:
        async with SessionLocal() as db:
            # Находим все активные розыгрыши
            active_gws = (await db.execute(
                select(Giveaway).where(Giveaway.status == "active")
            )).scalars().all()
            
            # Для каждого активного розыгрыша закидываем задачу на обновление кнопки
            for gw in active_gws:
                celery.send_task("tasks.giveaway_tasks.task_update_button_count", args=[gw.id])
    finally:
        await engine.dispose()