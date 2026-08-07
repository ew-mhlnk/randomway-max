"""backend/celery_app.py — MAX version"""
import os
from celery import Celery
from celery.schedules import crontab
from dotenv import load_dotenv

load_dotenv()

redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")

celery = Celery(
    "randomway_max_tasks",
    broker=redis_url,
    backend=redis_url,
    include=["tasks.scheduled_tasks"],
)

celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
)

celery.conf.beat_schedule = {
    # Завершаем розыгрыши, у которых вышло время
    "check-expired-giveaways-every-minute": {
        "task": "tasks.scheduled_tasks.check_expired_giveaways",
        "schedule": crontab(minute="*"),
    },
    # Публикуем отложенные розыгрыши, у которых наступил старт
    "check-pending-giveaways-every-minute": {
        "task": "tasks.scheduled_tasks.check_pending_giveaways",
        "schedule": crontab(minute="*"),
    },
    # Обновление счётчика на кнопке периодической задачей НЕ нужно:
    # в MAX-версии счётчик обновляется при каждом клике (PUT /messages).
}