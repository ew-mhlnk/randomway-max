"""backend/handlers/channels.py — подключение каналов и групп.

В MAX нет окна «выбрать канал», поэтому канал подключается так:
  1) владелец добавляет бота администратором в канал → приходит событие bot_added,
     бот записывает канал на того, кто его добавил, и пишет ему в личку;
  2) если бот уже был в канале — можно переслать боту любой пост из этого канала.
"""
import logging

from sqlalchemy.future import select

from database import AsyncSessionLocal
from models import Channel
from services import fsm
from services.max_api import MaxBot, MaxApiError
from services.max_utils import esc, is_chat_admin, chat_public_link
from handlers.common import back_keyboard, reply

WAITING_CHANNEL = "waiting_for_channel"


class ChannelOwnedByAnother(Exception):
    """Канал уже добавлен другим действующим администратором."""


async def channel_instructions(bot: MaxBot) -> str:
    name = (await bot.get_me()).get("username", "")
    return (
        "📢 <b>Как подключить канал или группу</b>\n\n"
        f"1. Откройте канал → «Администраторы» → добавьте бота <b>@{esc(name)}</b>.\n"
        "2. Оставьте боту права на публикацию и редактирование сообщений.\n"
        "3. Готово — я сам пришлю сообщение, что канал добавлен.\n\n"
        "Если бот уже админ в канале — просто перешлите мне любой пост из него.\n\n"
        "Для отмены — /cancel"
    )


async def ask_channel(bot: MaxBot, user_id: int) -> None:
    await fsm.set(user_id, WAITING_CHANNEL)
    await reply(bot, user_id, await channel_instructions(bot))


async def save_chat(bot: MaxBot, chat_id: int, owner_id: int) -> tuple[dict, bool]:
    """Записывает канал на owner_id. Возвращает (данные чата из MAX, новый ли канал)."""
    chat = await bot.get_chat(chat_id)
    title = (chat.get("title") or "Без названия")[:255]
    link = chat_public_link(chat)
    icon = (chat.get("icon") or {}).get("url")
    count = chat.get("participants_count")

    async with AsyncSessionLocal() as db:
        existing = await db.scalar(select(Channel).where(Channel.telegram_id == chat_id))
        if existing:
            # Чужой канал не «перехватываем»: владелец меняется, только если прежний
            # владелец больше не администратор этого канала.
            if existing.owner_id != owner_id and existing.is_active \
                    and await is_chat_admin(bot, chat_id, existing.owner_id):
                raise ChannelOwnedByAnother()
            existing.title, existing.username, existing.invite_link = title, None, link
            existing.members_count, existing.photo_url = count, icon
            existing.is_active, existing.owner_id = True, owner_id
            await db.commit()
            return chat, False
        db.add(Channel(telegram_id=chat_id, owner_id=owner_id, title=title, username=None,
                       invite_link=link, members_count=count, photo_url=icon))
        await db.commit()
        return chat, True


def _added_text(chat: dict) -> str:
    kind = "Канал" if chat.get("type") == "channel" else "Группа"
    count = f"{chat.get('participants_count') or 0:,}".replace(",", " ")
    text = (f"🎉 {kind} <b>{esc(chat.get('title'))}</b> подключён!\n"
            f"👥 Участников: <b>{count}</b>\n\n"
            "Вернитесь в приложение — он уже в списке.")
    if not chat_public_link(chat):
        text += ("\n\n⚠️ У канала нет публичной ссылки. Если он будет спонсором, участники "
                 "не смогут перейти в него из розыгрыша — найдут только через поиск по названию.")
    return text


async def register(bot: MaxBot, chat_id: int, user_id: int) -> None:
    """Общая часть для bot_added и пересланного поста."""
    if not await is_chat_admin(bot, chat_id, user_id):
        await reply(bot, user_id,
                    "❌ Подключить канал может только его администратор.\n"
                    "Если бот не видит участников, сделайте его администратором канала и попробуйте снова.")
        return
    try:
        chat, _ = await save_chat(bot, chat_id, user_id)
    except ChannelOwnedByAnother:
        await reply(bot, user_id, "ℹ️ Этот канал уже подключил другой администратор.\n"
                                  "Розыгрыши в нём может создавать тот, кто его подключил.",
                    [await back_keyboard(bot)])
        return
    await fsm.clear(user_id)
    await reply(bot, user_id, _added_text(chat), [await back_keyboard(bot)])


async def on_bot_added(bot: MaxBot, update: dict) -> None:
    chat_id, user = update.get("chat_id"), update.get("user") or {}
    user_id = user.get("user_id")
    if not chat_id or not user_id:
        return
    try:
        await register(bot, int(chat_id), int(user_id))
    except MaxApiError as e:
        logging.error(f"bot_added {chat_id}: {e}")
        await reply(bot, int(user_id),
                    "❌ Не получилось подключить канал. Убедитесь, что бот — администратор, "
                    "и перешлите мне любой пост из канала.")


async def on_bot_removed(bot: MaxBot, update: dict) -> None:
    chat_id = update.get("chat_id")
    if not chat_id:
        return
    async with AsyncSessionLocal() as db:
        ch = await db.scalar(select(Channel).where(Channel.telegram_id == int(chat_id)))
        if ch and ch.is_active:
            ch.is_active = False
            await db.commit()
            await reply(bot, ch.owner_id,
                        f"ℹ️ Бота убрали из «{esc(ch.title)}», канал больше не в списке.\n"
                        "Чтобы вернуть его — снова добавьте бота администратором.")


async def on_forward(bot: MaxBot, user_id: int, message: dict) -> bool:
    """Пересланный пост из канала → подключаем этот канал. True — сообщение обработано."""
    link = message.get("link") or {}
    chat_id = link.get("chat_id")
    if link.get("type") != "forward" or not chat_id:
        return False
    try:
        await bot.get_my_membership(int(chat_id))
    except MaxApiError:
        await reply(bot, user_id, "❌ Бота нет в этом канале. Сначала добавьте его администратором.\n\n"
                    + await channel_instructions(bot))
        return True
    try:
        await register(bot, int(chat_id), user_id)
    except MaxApiError as e:
        logging.error(f"forward register {chat_id}: {e}")
        await reply(bot, user_id, "❌ Не получилось подключить канал. Проверьте, что бот — администратор.")
    return True
