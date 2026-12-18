# backend/api/dependencies.py
import os
import hmac
import hashlib
import urllib.parse
import json
import time
from fastapi import HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import redis.asyncio as aioredis  # <-- ДОБАВИЛИ

security = HTTPBearer()
BOT_TOKEN = os.getenv("BOT_TOKEN")

def validate_init_data(init_data: str) -> dict | None:
    """Проверка подписи данных запуска мини-приложения MAX (window.WebApp.initData).
    Схема та же, что в Telegram: HMAC-SHA256 с ключом HMAC("WebAppData", токен бота)."""
    if not init_data or not BOT_TOKEN:
        return None
    parsed_data = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
    hash_val = parsed_data.pop("hash", None)
    if not hash_val:
        return None
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed_data.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated_hash, hash_val):
        return None
    try:
        auth_date = int(parsed_data.get("auth_date", 0))
    except ValueError:
        return None
    if auth_date > 10**12:          # MAX может присылать время в миллисекундах
        auth_date //= 1000
    if time.time() - auth_date > 86400:  # Данные запуска живут 24 часа
        return None
    try:
        user = json.loads(parsed_data.get("user", "{}"))
    except ValueError:
        return None
    if not isinstance(user, dict):
        return None
    uid = user.get("id") or user.get("user_id")
    if not uid:
        return None
    user["id"] = int(uid)
    return user


def get_user_id(credentials: HTTPAuthorizationCredentials = Depends(security)) -> int:
    user_data = validate_init_data(credentials.credentials)
    if not user_data:
        raise HTTPException(status_code=401, detail="Неверная подпись MAX")
    return user_data["id"]

# --- НОВЫЙ REDIS RATE LIMITER ---
_redis_client = None

async def get_redis():
    global _redis_client
    if _redis_client is None:
        _redis_client = await aioredis.from_url(
            os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            decode_responses=True
        )
    return _redis_client

async def check_rate_limit(user_id: int) -> bool:
    try:
        r = await get_redis()
        key = f"rl:join:{user_id}"
        count = await r.incr(key)
        if count == 1:
            await r.expire(key, 10)  # Окно 10 секунд
        return count <= 5            # Максимум 5 запросов за 10 сек
    except Exception:
        # Если Redis почему-то упал, пропускаем юзера, чтобы не сломать приложение
        return True