"""backend/services/publish_service.py

Срез №4: публикация поста розыгрыша в каналы.

Логика:
  1. Розыгрыш принадлежит создателю и в статусе draft/scheduled
  2. Собираем текст из шаблона и кнопку «Участвовать» с JoinPayload
  3. Шлём в каждый publish-канал
  4. Сохраняем mid первого поста (в MAX id сообщения — строка!)
  5. Переводим розыгрыш в active

Счётчик участников на кнопке «(0)» — обновление в следующем срезе (celery).
"""
import logging

from maxapi.types import CallbackButton
from maxapi.utils.inline_keyboard import InlineKeyboardBuilder
from sqlalchemy import select

from database import AsyncSessionLocal
from models import Giveaway, PostTemplate
from payloads import JoinPayload
from services.giveaway_service import GiveawayError


def build_join_keyboard(giveaway_id: int, button_emoji: str, button_text: str,
                        participants: int = 0):
    """Клавиатура с кнопкой «Участвовать (N)»."""
    builder = InlineKeyboardBuilder()
    builder.row(
        CallbackButton(
            text=f"{button_emoji} {button_text} ({participants})",
            payload=JoinPayload(giveaway_id=giveaway_id).pack(),
        )
    )
    return builder.as_markup()


def _extract_mid(result) -> str | None:
    """Достаёт id сообщения из ответа send_message (структуру логируем)."""
    for path in (
        lambda r: r.message.body.mid,
        lambda r: r.body.mid,
        lambda r: r.mid,
        lambda r: r.message.mid,
    ):
        try:
            mid = path(result)
            if mid:
                return str(mid)
        except AttributeError:
            continue
    return None


async def publish_giveaway(bot, creator_id: int | None, giveaway_id: int) -> dict:
    """Публикует розыгрыш. creator_id=None — системный вызов (celery).
    Возвращает {'title', 'channels': [...], 'errors': [...]}"""
    async with AsyncSessionLocal() as db:
        conditions = [
            Giveaway.id == giveaway_id,
            Giveaway.is_deleted == False,  # noqa: E712
        ]
        if creator_id is not None:
            conditions.append(Giveaway.creator_id == creator_id)
        gw = await db.scalar(select(Giveaway).where(*conditions))
        if gw is None:
            raise GiveawayError("Розыгрыш не найден")
        if gw.status not in ("draft", "scheduled"):
            raise GiveawayError(f"Розыгрыш уже в статусе «{gw.status}» — публиковать можно только черновики")

        tpl = await db.get(PostTemplate, gw.template_id)
        if tpl is None:
            raise GiveawayError("Шаблон поста не найден")

        kb = build_join_keyboard(gw.id, gw.button_emoji, gw.button_text, 0)

        published, errors = [], []
        for chat_id in (gw.publish_channel_ids or []):
            try:
                result = await bot.send_message(
                    chat_id=chat_id,
                    text=tpl.text,
                    attachments=[kb],
                )
                # Диагностика структуры ответа (первые публикации)
                try:
                    logging.info("send_message result dump: %s", result.model_dump())
                except Exception:
                    logging.info("send_message result repr: %r", result)

                mid = _extract_mid(result)
                if gw.post_message_id is None and mid:
                    gw.post_message_id = mid
                    gw.post_channel_id = chat_id
                published.append(chat_id)
            except Exception as e:
                logging.error("Публикация в %s не удалась: %s", chat_id, e)
                errors.append(f"канал {chat_id}: {e}")

        if not published:
            raise GiveawayError("Не удалось опубликовать ни в один канал: " + "; ".join(errors))

        gw.status = "active"
        gw.is_active = True
        await db.commit()

        return {"id": gw.id, "title": gw.title, "channels": published, "errors": errors}