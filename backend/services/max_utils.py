"""backend/services/max_utils.py — общие помощники для работы с MAX."""
import os
import html
import asyncio
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from services.max_api import MaxBot, MaxApiError

# В MAX нет тега «покажи время в поясе читателя», поэтому пишем время в одном поясе
# и подписываем его. По умолчанию — московское.
DISPLAY_TZ = os.getenv("DISPLAY_TZ", "Europe/Moscow")
DISPLAY_TZ_LABEL = os.getenv("DISPLAY_TZ_LABEL", "МСК")


def esc(value) -> str:
    """Экранирует пользовательский текст для format=html."""
    return html.escape(str(value if value is not None else ""), quote=False)


def fmt_time(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        local = dt.astimezone(ZoneInfo(DISPLAY_TZ))
    except Exception:
        local = dt.astimezone(timezone.utc)
        return local.strftime("%d.%m.%Y %H:%M UTC")
    return local.strftime(f"%d.%m.%Y %H:%M {DISPLAY_TZ_LABEL}")


async def get_bot_username(bot: MaxBot) -> str:
    return os.getenv("BOT_USERNAME") or (await bot.get_me()).get("username", "")


async def app_link(bot: MaxBot, start_param: str | None = None) -> str:
    """Ссылка, которая открывает мини-приложение (по желанию — с параметром)."""
    base = f"https://max.ru/{await get_bot_username(bot)}?startapp"
    return f"{base}={start_param}" if start_param else base


async def bot_link(bot: MaxBot, start: str) -> str:
    """Ссылка на диалог с ботом с параметром старта (придёт в событии bot_started)."""
    return f"https://max.ru/{await get_bot_username(bot)}?start={start}"


async def giveaway_link(bot: MaxBot, giveaway_id: int) -> str:
    return await app_link(bot, f"gw_{giveaway_id}")


async def get_member(bot: MaxBot, chat_id: int, user_id: int) -> dict | None:
    """Запись участника чата или None, если человека там нет. Ошибки MAX — пробрасываются."""
    members = await asyncio.wait_for(bot.get_members(chat_id, [user_id]), timeout=10.0)
    for m in members:
        if int(m.get("user_id", 0)) == int(user_id):
            return m
    return None


async def is_chat_admin(bot: MaxBot, chat_id: int, user_id: int) -> bool:
    """True, только если MAX подтвердил, что пользователь — админ или владелец чата."""
    try:
        m = await get_member(bot, chat_id, user_id)
        return bool(m and (m.get("is_owner") or m.get("is_admin")))
    except Exception as e:
        logging.warning(f"is_chat_admin({chat_id}, {user_id}) failed: {e}")
        return False


async def check_member(bot: MaxBot, chat_id: int, user_id: int, attempts: int = 2) -> bool | None:
    """Подписан ли пользователь. None — MAX так и не ответил (после повторной попытки)."""
    for i in range(attempts):
        try:
            return (await get_member(bot, chat_id, user_id)) is not None
        except MaxApiError as e:
            logging.warning(f"check_member({chat_id}, {user_id}) attempt {i + 1}: {e}")
        except Exception as e:
            logging.warning(f"check_member({chat_id}, {user_id}) attempt {i + 1}: {e}")
        await asyncio.sleep(0.5)
    return None


def user_display(user, *, with_id: bool = False) -> str:
    """Имя пользователя для текстов (html). В MAX нет ссылки «на профиль по id»,
    поэтому показываем @ник или имя; создателю розыгрыша — ещё и ID."""
    name = esc(user.first_name) or "Участник"
    if user.username:
        name = f"@{esc(user.username)}"
    if with_id:
        name += f" (ID {user.telegram_id})"
    return name


def chat_public_link(chat: dict) -> str | None:
    link = chat.get("link")
    if not link:
        return None
    if link.startswith("http"):
        return link
    return f"https://max.ru/{link.lstrip('@/')}"
