import os
import hmac
import hashlib
import logging
from contextlib import asynccontextmanager

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api import api_router
from services.max_api import MaxBot
from handlers.dispatcher import handle_update, update_key, UPDATE_TYPES, BOT_COMMANDS

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
load_dotenv()

BOT_TOKEN      = os.getenv("BOT_TOKEN", "")
WEBHOOK_URL    = os.getenv("WEBHOOK_URL", "https://api-max.randomway.pro").rstrip("/")
WEBHOOK_PATH   = "/webhook"
WEBHOOK_SECRET = hashlib.sha256(("max-webhook:" + BOT_TOKEN).encode()).hexdigest()[:32]
FRONTEND_ORIGINS = [o.strip() for o in os.getenv(
    "FRONTEND_ORIGINS", "https://max.randomway.pro").split(",") if o.strip()]

bot = MaxBot(BOT_TOKEN)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.bot = bot
    app.state.bot_id = 0
    try:
        me = await bot.get_me()
        os.environ["BOT_USERNAME"] = me.get("username") or ""
        app.state.bot_id = me.get("user_id") or 0
        logging.info(f"✅ MAX бот: @{me.get('username')} (id {me.get('user_id')})")
    except Exception as e:
        logging.error(f"MAX get_me failed: {e}")
    try:
        await bot.set_commands(BOT_COMMANDS)
    except Exception as e:
        logging.warning(f"set_commands failed: {e}")
    try:
        url = f"{WEBHOOK_URL}{WEBHOOK_PATH}"
        # Убираем старые подписки на другие адреса, чтобы события не уходили «в никуда»
        for sub in await bot.get_subscriptions():
            if sub.get("url") and sub["url"] != url:
                await bot.unsubscribe(sub["url"])
        await bot.subscribe(url, UPDATE_TYPES, WEBHOOK_SECRET)
        logging.info(f"✅ Вебхук MAX: {url}")
    except Exception as e:
        logging.error(f"Webhook setup failed: {e}")
    yield


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "PUT", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(api_router)


async def _is_duplicate(update: dict) -> bool:
    key = update_key(update)
    if not key:
        return False
    try:
        from api.dependencies import get_redis
        r = await get_redis()
        return not await r.set(key, "1", nx=True, ex=3600)
    except Exception:
        return False


async def process_update_safe(update: dict):
    try:
        if await _is_duplicate(update):
            return
        await handle_update(bot, update)
    except Exception as e:
        logging.error(f"❌ Ошибка при обработке события MAX: {e}", exc_info=True)


@app.post(WEBHOOK_PATH)
async def max_webhook(request: Request, bg_tasks: BackgroundTasks):
    secret = request.headers.get("X-Max-Bot-Api-Secret", "")
    if not hmac.compare_digest(secret, WEBHOOK_SECRET):
        raise HTTPException(status_code=403, detail="Invalid secret")
    update = await request.json()
    if isinstance(update, dict):
        bg_tasks.add_task(process_update_safe, update)
    return JSONResponse({"ok": True})


@app.get("/health")
async def health():
    from database import engine
    import redis.asyncio as aioredis
    errors = {}
    try:
        async with engine.connect() as conn:
            from sqlalchemy import text
            await conn.execute(text("SELECT 1"))
    except Exception as e:
        errors["postgres"] = str(e)
    try:
        r = aioredis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), socket_connect_timeout=2)
        await r.ping()
        await r.aclose()
    except Exception as e:
        errors["redis"] = str(e)
    if errors:
        return JSONResponse(status_code=503, content={"status": "unhealthy", "errors": errors})
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
