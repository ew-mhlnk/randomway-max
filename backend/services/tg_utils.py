"""backend/services/tg_utils.py — общие помощники для работы с Telegram."""
import os
import html
import asyncio
import logging

import aiohttp
from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter

ADMIN_STATUSES = ("creator", "administrator")
NOT_MEMBER_STATUSES = ("left", "kicked", "banned")

_bot_username: str | None = None


def tg_time(dt, fmt: str = "dt") -> str:
    """Дата/время, которые Telegram сам покажет в часовом поясе и формате ЧИТАТЕЛЯ
    (тег <tg-time>, Bot API 9.5). Внутри — запасной текст в UTC для старых клиентов.
    fmt: d/D — дата, t/T — время, w — день недели, r — «через 2 часа»."""
    if dt is None:
        return "—"
    from datetime import timezone
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    fallback = dt.astimezone(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    return f'<tg-time unix="{int(dt.timestamp())}" format="{fmt}">{fallback}</tg-time>'


def esc(value) -> str:
    """Экранирует пользовательский текст для parse_mode=HTML."""
    return html.escape(str(value if value is not None else ""), quote=False)


async def get_bot_username(bot: Bot) -> str:
    """Username бота. Запрашиваем у Telegram один раз на процесс."""
    global _bot_username
    if not _bot_username:
        _bot_username = os.getenv("BOT_USERNAME") or (await bot.get_me()).username
    return _bot_username


async def giveaway_link(bot: Bot, giveaway_id: int) -> str:
    username = await get_bot_username(bot)
    return f"https://t.me/{username}/{os.getenv('MINI_APP_SHORT_NAME', 'randomway')}?startapp=gw_{giveaway_id}"


async def is_chat_admin(bot: Bot, chat_id: int | str, user_id: int) -> bool:
    """True, только если Telegram подтвердил, что пользователь — админ или владелец чата."""
    try:
        member = await asyncio.wait_for(
            bot.get_chat_member(chat_id=chat_id, user_id=user_id), timeout=5.0)
        return member.status in ADMIN_STATUSES
    except Exception as e:
        logging.warning(f"is_chat_admin({chat_id}, {user_id}) failed: {e}")
        return False


async def check_member(bot: Bot, chat_id: int, user_id: int, attempts: int = 2) -> bool | None:
    """Подписан ли пользователь. None — Telegram так и не ответил (после повторной попытки)."""
    tries = 0
    while tries < attempts:
        try:
            m = await asyncio.wait_for(
                bot.get_chat_member(chat_id=chat_id, user_id=user_id), timeout=5.0)
            return m.status not in NOT_MEMBER_STATUSES
        except TelegramRetryAfter as e:
            # Лимит Telegram — это не ошибка проверки, просто ждём и не тратим попытку
            await asyncio.sleep(min(e.retry_after + 1, 60))
        except Exception as e:
            tries += 1
            logging.warning(f"check_member({chat_id}, {user_id}) attempt {tries}: {e}")
            await asyncio.sleep(0.5)
    return None


async def tg_call(bot: Bot, method: str, params: dict) -> dict:
    """Сырой вызов Bot API (нужен для новых полей кнопок). Один раз ждёт при 429."""
    url = f"https://api.telegram.org/bot{bot.token}/{method}"
    for attempt in range(2):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                async with session.post(url, json=params) as resp:
                    data = await resp.json()
        except Exception as e:
            logging.error(f"{method} request error: {e}")
            return {"ok": False, "description": str(e)}
        retry_after = (data.get("parameters") or {}).get("retry_after")
        if not data.get("ok") and retry_after and attempt == 0:
            await asyncio.sleep(min(int(retry_after) + 1, 60))
            continue
        return data
    return data
