"""backend/handlers/start.py

Срез №1: базовые хендлеры.
  • bot_started — пользователь нажал «Начать» в чате с ботом
  • /start      — приветствие + кнопка открытия мини-приложения

Deep links (newpost, newchannel, gw_, checklot) в MAX устроены иначе, чем в TG
(через payload у BotStarted / utils.deep_linking). Их разберём в срезе с каналами.
"""
import logging

from maxapi import Router
from maxapi.types import BotStarted, MessageCreated, CommandStart, OpenAppButton
from maxapi.utils.inline_keyboard import InlineKeyboardBuilder

router = Router()

GREETING = (
    "👋 Привет! Я <b>RandomWay</b> — бот для честных розыгрышей в MAX.\n\n"
    "Нажми кнопку ниже, чтобы открыть приложение 👇"
)


def _open_app_kb(bot):
    """Кнопка открытия мини-приложения. Если бот ещё не инициализирован
    (нет bot.me) — вернём None, чтобы не уронить хендлер."""
    me = getattr(bot, "me", None)
    if not me:
        return None
    builder = InlineKeyboardBuilder()
    builder.row(
        OpenAppButton(
            text="🎲 Открыть RandomWay",
            web_app=me.username,
            contact_id=me.user_id,
        )
    )
    return builder.as_markup()


@router.bot_started()
async def on_bot_started(event: BotStarted):
    kb = _open_app_kb(event.bot)
    attachments = [kb] if kb else None
    await event.bot.send_message(
        chat_id=event.chat_id,
        text=GREETING,
        attachments=attachments,
    )


@router.message_created(CommandStart())
async def on_start(event: MessageCreated):
    kb = _open_app_kb(event.bot)
    attachments = [kb] if kb else None
    try:
        await event.message.answer(GREETING, attachments=attachments)
    except Exception as e:
        # Если кнопка мини-аппа ещё не сконфигурирована в панели MAX —
        # хотя бы отправим текст.
        logging.warning("start: не удалось отправить с кнопкой (%s), шлю без неё", e)
        await event.message.answer(GREETING)