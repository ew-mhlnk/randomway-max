"""backend/tasks/giveaway_tasks.py"""
import asyncio
import logging
from celery_app import celery
from services.giveaway_service import giveaway_service


@celery.task(name="tasks.giveaway_tasks.task_publish_giveaway")
def task_publish_giveaway(giveaway_id: int):
    """Celery-задача для публикации поста по каналам"""
    logging.info(f"CELERY: Запуск публикации для розыгрыша {giveaway_id}")
    asyncio.run(_run_publish(giveaway_id))
    return f"Published {giveaway_id}"


@celery.task(name="tasks.giveaway_tasks.task_finalize_giveaway")
def task_finalize_giveaway(giveaway_id: int):
    """Celery-задача для подведения итогов и рулетки"""
    logging.info(f"CELERY: Подведение итогов для розыгрыша {giveaway_id}")
    asyncio.run(_run_finalize(giveaway_id))
    return f"Finalized {giveaway_id}"


async def _run_publish(giveaway_id: int):
    # ФИКС: убран engine.dispose() — он убивал глобальный пул соединений для всех воркеров
    try:
        await giveaway_service._post_to_channels_task(giveaway_id)
    except Exception as e:
        logging.error(f"task_publish_giveaway error for {giveaway_id}: {e}", exc_info=True)


async def _run_finalize(giveaway_id: int):
    # ФИКС: убран engine.dispose() — он убивал глобальный пул соединений для всех воркеров
    try:
        await giveaway_service._finalize_giveaway_task(giveaway_id)
    except Exception as e:
        logging.error(f"task_finalize_giveaway error for {giveaway_id}: {e}", exc_info=True)


@celery.task(name="tasks.giveaway_tasks.task_update_button_count")
def task_update_button_count(giveaway_id: int):
    logging.info(f"CELERY: Обновление счетчика для розыгрыша {giveaway_id}")
    asyncio.run(_run_update_button(giveaway_id))
    return f"Updated {giveaway_id}"


async def _run_update_button(giveaway_id: int):
    import os
    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    from services.giveaway_service import CelerySessionLocal
    
    try:
        async with Bot(
            token=os.getenv("BOT_TOKEN"), 
            default=DefaultBotProperties(parse_mode=ParseMode.HTML)
        ) as bot:
            async with CelerySessionLocal() as db:
                await giveaway_service.update_giveaway_button_count(db, bot, giveaway_id)
    except Exception as e:
        logging.error(f"task_update_button_count error for {giveaway_id}: {e}", exc_info=True)