"""backend/services/max_raw.py

Тонкие прямые вызовы MAX Bot API (platform-api2.max.ru) для операций,
где важен точный контроль формата (по официальным докам dev.max.ru):

  • POST /answers          — ответ на нажатие кнопки (notification / message)
  • PUT  /messages         — редактирование сообщения (обновить счётчик)
  • GET  /chats/{id}/members?user_ids= — проверка членства (подписки)

Формат inline_keyboard подтверждён реальными дампами из логов.
"""
import logging

import aiohttp

from config import settings

BASE = "https://platform-api2.max.ru"


def _headers() -> dict:
    return {
        "Authorization": settings.max_bot_token,
        "Content-Type": "application/json",
    }


def build_keyboard_raw(giveaway_id: int, button_emoji: str, button_text: str,
                       participants: int) -> list[dict]:
    """Attachments с кнопкой «Участвовать (N)» в сыром формате MAX."""
    return [{
        "type": "inline_keyboard",
        "payload": {
            "buttons": [[{
                "type": "callback",
                "text": f"{button_emoji} {button_text} ({participants})",
                "payload": f"join|{giveaway_id}",
            }]]
        },
    }]


async def answer_callback(callback_id: str,
                          notification: str | None = None,
                          message: dict | None = None) -> bool:
    """POST /answers — одноразовое уведомление и/или обновлённое сообщение."""
    body: dict = {}
    if notification:
        body["notification"] = notification
    if message:
        body["message"] = message
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                f"{BASE}/answers",
                params={"callback_id": callback_id},
                json=body,
                headers=_headers(),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status != 200:
                    logging.warning("answers %s: %s", resp.status, data)
                    return False
                return True
    except Exception as e:
        logging.error("answer_callback failed: %s", e)
        return False


async def edit_message(message_id: str, text: str, attachments: list[dict]) -> bool:
    """PUT /messages — заменить текст/клавиатуру опубликованного поста."""
    try:
        async with aiohttp.ClientSession() as s:
            async with s.put(
                f"{BASE}/messages",
                params={"message_id": message_id},
                json={"text": text, "attachments": attachments},
                headers=_headers(),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status != 200:
                    logging.warning("edit_message %s: %s", resp.status, data)
                    return False
                return True
    except Exception as e:
        logging.error("edit_message failed: %s", e)
        return False


async def check_membership(chat_id: int, user_id: int) -> bool | None:
    """GET /chats/{id}/members?user_ids= → True/False; None при ошибке API.

    ВАЖНО: None (не смогли проверить) — это НЕ «подписан». Решение, как
    трактовать None, принимает вызывающая сторона.
    """
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                f"{BASE}/chats/{chat_id}/members",
                params={"user_ids": str(user_id)},
                headers=_headers(),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                data = await resp.json(content_type=None)
                if resp.status != 200:
                    logging.warning("members %s %s: %s", chat_id, resp.status, data)
                    return None
                members = data.get("members") or []
                return any(
                    (m.get("user_id") == user_id) for m in members if isinstance(m, dict)
                )
    except Exception as e:
        logging.error("check_membership(%s,%s) failed: %s", chat_id, user_id, e)
        return None