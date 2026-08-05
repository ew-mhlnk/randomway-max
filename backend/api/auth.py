"""backend/api/auth.py

Авторизация запросов мини-приложения MAX.

Алгоритм (из доков dev.max.ru/docs/webapps/validation) — как в Telegram:
  1. secret_key = HMAC_SHA256(key="WebAppData", msg=BOT_TOKEN)
  2. Из launch_params убираем hash, сортируем пары key=value, соединяем '\n'
  3. sign = hex(HMAC_SHA256(key=secret_key, msg=data_check_string))
  4. sign == hash → данные подлинные, берём user из параметров

Клиент шлёт заголовок:  Authorization: Max <launch_params>

DEV-РЕЖИМ (пока мини-аппа нет): если задан settings.dev_api_token,
принимаем  Authorization: Dev <token>:<user_id>  — удобно для curl.
В проде dev_api_token просто не задаём.
"""
import hashlib
import hmac
import json
import logging
from urllib.parse import parse_qsl

from fastapi import HTTPException
from fastapi.security import APIKeyHeader
from fastapi import Security

from config import settings

# Схема для Swagger UI: кнопка Authorize просит значение заголовка Authorization.
# Вставлять целиком: "Dev <токен>:<user_id>" или "Max <launch_params>"
auth_header_scheme = APIKeyHeader(name="Authorization", auto_error=False)


def _validate_launch_params(launch_params: str) -> dict:
    """Проверяет подпись и возвращает словарь параметров. Бросает ValueError."""
    pairs = dict(parse_qsl(launch_params, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise ValueError("no hash in launch_params")

    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(
        b"WebAppData", settings.max_bot_token.encode(), hashlib.sha256
    ).digest()
    calculated = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(calculated, received_hash):
        raise ValueError("hash mismatch")
    return pairs


def _extract_user_id(params: dict) -> int:
    """Достаёт user_id из параметров запуска (поле user — JSON-строка)."""
    raw_user = params.get("user")
    if raw_user:
        try:
            user = json.loads(raw_user)
            uid = user.get("user_id") or user.get("id")
            if uid:
                return int(uid)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    # запасные варианты плоских полей
    for key in ("user_id", "chat_id"):
        if params.get(key):
            try:
                return int(params[key])
            except ValueError:
                continue
    raise ValueError("no user id in launch_params")


async def get_current_user_id(authorization: str = Security(auth_header_scheme)) -> int:
    """FastAPI-зависимость: возвращает user_id авторизованного пользователя."""
    if not authorization:
        raise HTTPException(401, "Missing Authorization header")
    authorization = authorization.strip()

    scheme, _, payload = authorization.partition(" ")
    scheme = scheme.lower()

    # DEV-режим для проверки curl'ом (работает только если задан dev_api_token)
    if scheme == "dev" and settings.dev_api_token:
        token, _, uid = payload.partition(":")
        if hmac.compare_digest(token, settings.dev_api_token) and uid.isdigit():
            return int(uid)
        raise HTTPException(401, "Invalid dev token")

    if scheme == "max":
        try:
            params = _validate_launch_params(payload)
            return _extract_user_id(params)
        except ValueError as e:
            logging.warning("launch_params validation failed: %s", e)
            raise HTTPException(401, "Invalid launch params")

    raise HTTPException(401, "Unsupported auth scheme")