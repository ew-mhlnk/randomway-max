"""backend/main.py — MAX version

Тонкий слой сборки:
  • создаёт FastAPI-приложение
  • подключает MAX-вебхук через FastAPIMaxWebhook (свой /webhook + проверка секрета)
  • на старте регистрирует подписку вебхука в MAX и команды бота
  • отдаёт /health (проверка Postgres + Redis)

Вся логика бота — в handlers/, вся бизнес-логика — в services/ (позже),
REST — в api/. main.py остаётся тонким.
"""
import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from maxapi.webhook.fastapi import FastAPIMaxWebhook

from config import settings
from bot_instance import bot, dp
from handlers import setup_handlers
from api import api_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

# 1) Подключаем хендлеры к диспетчеру
setup_handlers(dp)

# 2) MAX webhook-адаптер: сам проверяет заголовок X-Max-Bot-Api-Secret
webhook = FastAPIMaxWebhook(dp=dp, bot=bot, secret=settings.resolved_webhook_secret)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Инициализация диспетчера MAX делается его собственным lifespan —
    # оборачиваем его и добавляем свою стартовую логику.
    async with webhook.lifespan(app):
        # Кто мы (заодно наполняем bot.me для кнопки мини-аппа)
        try:
            me = await bot.get_me()
            logging.info("🤖 Bot: @%s (id=%s)", me.username, me.user_id)
        except Exception as e:
            logging.error("get_me failed: %s", e)

        # Регистрируем вебхук на стороне MAX
        try:
            await bot.subscribe_webhook(
                url=settings.full_webhook_url,
                secret=settings.resolved_webhook_secret,
            )
            logging.info("✅ Webhook подписан: %s", settings.full_webhook_url)
        except Exception as e:
            logging.error("subscribe_webhook failed: %s", e)

        # Команды бота
        try:
            from maxapi.types import BotCommand
            await bot.set_my_commands(
                BotCommand(name="/start", description="Открыть RandomWay"),
                BotCommand(name="/newchannel", description="Подключить канал или группу"),
                BotCommand(name="/mychannels", description="Мои подключённые каналы"),
                BotCommand(name="/checkrights", description="Проверить права бота в каналах"),
                BotCommand(name="/newpost", description="Создать пост для розыгрыша"),
                BotCommand(name="/myposts", description="Мои посты"),
                BotCommand(name="/cancel", description="Отменить текущее действие"),
                BotCommand(name="/publish", description="Опубликовать розыгрыш"),
                BotCommand(name="/finish", description="Завершить розыгрыш и выбрать победителей"),
            )
        except Exception as e:
            logging.error("set_my_commands failed: %s", e)

        yield


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.mini_app_url],
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "PUT", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)

# Маршрут вебхука MAX (POST /webhook)
webhook.setup(app, path=settings.webhook_path)

# REST API мини-приложения
app.include_router(api_router)


@app.get("/health")
async def health():
    from database import engine
    import redis.asyncio as aioredis
    from sqlalchemy import text

    errors = {}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as e:
        errors["postgres"] = str(e)
    try:
        r = await aioredis.from_url(settings.redis_url, socket_connect_timeout=2)
        await r.ping()
        await r.aclose()
    except Exception as e:
        errors["redis"] = str(e)

    if errors:
        return JSONResponse(status_code=503, content={"status": "unhealthy", "errors": errors})
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)