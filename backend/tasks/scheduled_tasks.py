"""backend/tasks/scheduled_tasks.py

Периодические задачи (запускает celery beat раз в минуту):

  • check_expired_giveaways — активные розыгрыши с истёкшим end_date → финализация
  • check_pending_giveaways — отложенные (scheduled) с наступившим start_date → публикация

Особенности запуска async-кода в celery:
  каждый вызов задачи = новый event loop (asyncio.run), поэтому в начале и в
  конце делаем engine.dispose(): пул соединений SQLAlchemy привязан к loop'у,
  и без сброса соединения из прошлого запуска ломают текущий.
"""
import asyncio
import logging
from datetime import datetime, timezone

from celery_app import celery

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


# ─────────────────────────── helpers ───────────────────────────

def _make_bot():
    from maxapi import Bot
    from config import settings
    return Bot(settings.max_bot_token)


async def _close_bot(bot) -> None:
    for attr in ("session", "_session"):
        s = getattr(bot, attr, None)
        if s is not None:
            try:
                await s.close()
            except Exception:
                pass


# ─────────────────────── финализация по времени ───────────────────────

@celery.task(name="tasks.scheduled_tasks.check_expired_giveaways")
def check_expired_giveaways():
    asyncio.run(_check_expired())


async def _check_expired():
    from database import engine, AsyncSessionLocal
    from sqlalchemy import select
    from models import Giveaway

    await engine.dispose()  # сброс пула от прошлого event loop
    try:
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as db:
            ids = list(await db.scalars(
                select(Giveaway.id).where(
                    Giveaway.status == "active",
                    Giveaway.is_deleted == False,  # noqa: E712
                    Giveaway.end_date != None,     # noqa: E711
                    Giveaway.end_date <= now,
                )
            ))
        if not ids:
            return

        logging.info("⏰ Авто-финализация: %s", ids)
        from services.finalize_service import finalize_giveaway
        bot = _make_bot()
        try:
            for gid in ids:
                try:
                    r = await finalize_giveaway(bot, creator_id=None, giveaway_id=gid)
                    logging.info("✅ Розыгрыш %s завершён, победителей: %s",
                                 gid, len(r["winners"]))
                except Exception as e:
                    logging.error("❌ Финализация %s: %s", gid, e)
        finally:
            await _close_bot(bot)
    finally:
        await engine.dispose()


# ─────────────────────── отложенный старт ───────────────────────

@celery.task(name="tasks.scheduled_tasks.check_pending_giveaways")
def check_pending_giveaways():
    asyncio.run(_check_pending())


async def _check_pending():
    from database import engine, AsyncSessionLocal
    from sqlalchemy import select
    from models import Giveaway

    await engine.dispose()
    try:
        now = datetime.now(timezone.utc)
        async with AsyncSessionLocal() as db:
            ids = list(await db.scalars(
                select(Giveaway.id).where(
                    Giveaway.status == "scheduled",
                    Giveaway.is_deleted == False,  # noqa: E712
                    Giveaway.start_date != None,   # noqa: E711
                    Giveaway.start_date <= now,
                )
            ))
        if not ids:
            return

        logging.info("🚀 Авто-публикация: %s", ids)
        from services.publish_service import publish_giveaway
        bot = _make_bot()
        try:
            for gid in ids:
                try:
                    r = await publish_giveaway(bot, creator_id=None, giveaway_id=gid)
                    logging.info("✅ Розыгрыш %s опубликован в %s канал(ов)",
                                 gid, len(r["channels"]))
                except Exception as e:
                    logging.error("❌ Публикация %s: %s", gid, e)
        finally:
            await _close_bot(bot)
    finally:
        await engine.dispose()