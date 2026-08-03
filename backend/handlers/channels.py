"""backend/handlers/channels.py

Срез №2: регистрация каналов/групп.
  • bot_added   — бота добавили в канал → сохраняем канал, проверяем права,
                  подтверждение шлём В ЛС тому, кто добавил (не в канал)
  • bot_removed — бота убрали → помечаем канал неактивным
  • /newchannel — инструкция, как подключить канал
  • /mychannels — список подключённых каналов

Важно (MAX-специфика): GET /chats больше не поддерживается, поэтому единственный
способ узнать о канале — поймать bot_added. Пользователь сам добавляет бота
админом (пересылки сообщения из канала, как в TG, здесь нет).
"""
import logging

from maxapi import Router
from maxapi.types import BotAdded, BotRemoved, MessageCreated, Command

from services.channel_service import (
    upsert_user, upsert_channel, deactivate_channel, list_channels,
)

router = Router()


async def _notify(bot, user_id: int, text: str) -> None:
    """Отправить сообщение пользователю в ЛС (по user_id)."""
    if not user_id:
        return
    try:
        await bot.send_message(user_id=user_id, text=text)
    except Exception as e:
        logging.warning("Не удалось отправить ЛС пользователю %s: %s", user_id, e)


async def _check_bot_rights(bot, chat_id: int) -> tuple[bool, bool]:
    """Проверяет, что бот админ и может публиковать. → (is_admin, can_write)."""
    try:
        me = await bot.get_me_from_chat(chat_id)
    except Exception as e:
        logging.warning("get_me_from_chat(%s) failed: %s", chat_id, e)
        return (False, False)

    # Диагностика: смотрим, что реально вернул MAX про права бота
    try:
        logging.info("get_me_from_chat dump: %s", me.model_dump())
    except Exception:
        logging.info("get_me_from_chat repr: %r", me)

    is_admin = bool(getattr(me, "is_admin", False) or getattr(me, "is_owner", False))
    perms = getattr(me, "permissions", None) or []
    perm_values = {str(getattr(p, "value", p)).lower() for p in perms}
    can_write = is_admin or ("write" in perm_values)
    return (is_admin, can_write)


@router.bot_added()
async def on_bot_added(event: BotAdded):
    chat = await event.fetch_chat()
    adder = await event.fetch_from_user()

    try:
        logging.info("bot_added chat dump: %s", chat.model_dump() if chat else None)
    except Exception:
        pass

    if chat is None:
        await _notify(event.bot, getattr(adder, "user_id", 0),
                      "Не удалось получить данные чата. Попробуйте переподключить бота.")
        return

    # Владелец в нашей системе — тот, кто добавил бота; запасной вариант — владелец чата
    owner_id = getattr(adder, "user_id", None) or getattr(chat, "owner_id", None)
    if not owner_id:
        logging.warning("bot_added: не удалось определить owner для chat_id=%s", chat.chat_id)
        return

    await upsert_user(
        user_id=owner_id,
        first_name=getattr(adder, "first_name", "") or "",
        username=getattr(adder, "username", None),
    )

    icon = getattr(chat, "icon", None)
    photo_url = getattr(icon, "url", None) if icon else None

    await upsert_channel(
        chat_id=chat.chat_id,
        owner_id=owner_id,
        title=chat.title or "Без названия",
        username=None,
        members_count=getattr(chat, "participants_count", None),
        photo_url=photo_url,
    )

    is_admin, can_write = await _check_bot_rights(event.bot, chat.chat_id)
    if is_admin and can_write:
        text = f"✅ Канал «{chat.title}» подключён к RandomWay! Можно создавать розыгрыши."
    else:
        text = (
            f"⚠️ Канал «{chat.title}» добавлен, но у бота недостаточно прав.\n"
            "Выдайте боту права администратора с возможностью публиковать сообщения, "
            "иначе он не сможет опубликовать пост розыгрыша."
        )
    # Подтверждение — в ЛС тому, кто добавил бота (НЕ в канал)
    await _notify(event.bot, owner_id, text)


@router.bot_removed()
async def on_bot_removed(event: BotRemoved):
    await deactivate_channel(event.chat_id)
    logging.info("bot_removed: канал %s помечен неактивным", event.chat_id)


@router.message_created(Command("newchannel"))
async def cmd_newchannel(event: MessageCreated):
    me = getattr(event.bot, "me", None)
    bot_name = f"@{me.username}" if me else "нашего бота"
    await event.message.answer(
        "Чтобы подключить канал или группу к RandomWay:\n\n"
        "1. Откройте нужный канал/группу в MAX\n"
        f"2. Добавьте {bot_name} в администраторы\n"
        "3. Выдайте право публиковать сообщения\n\n"
        "Как только добавите — я пришлю подтверждение сюда, в личные сообщения."
    )


@router.message_created(Command("checkrights"))
async def cmd_checkrights(event: MessageCreated):
    """Перепроверить права бота по всем подключённым каналам (актуально сейчас)."""
    user = await event.fetch_from_user()
    uid = getattr(user, "user_id", None)
    if not uid:
        await event.message.answer("Не удалось определить ваш профиль. Попробуйте /start.")
        return

    channels = await list_channels(uid)
    if not channels:
        await event.message.answer("У вас пока нет подключённых каналов.\nДобавьте через /newchannel.")
        return

    lines = []
    for c in channels:
        is_admin, can_write = await _check_bot_rights(event.bot, c["chat_id"])
        if is_admin and can_write:
            mark = "✅ права в порядке"
        elif is_admin:
            mark = "⚠️ админ, но нет права на публикацию"
        else:
            mark = "❌ бот не админ"
        lines.append(f"• {c['title']}: {mark}")

    await event.message.answer("Проверка прав бота:\n\n" + "\n".join(lines))


@router.message_created(Command("mychannels"))
async def cmd_mychannels(event: MessageCreated):
    user = await event.fetch_from_user()
    uid = getattr(user, "user_id", None)
    if not uid:
        await event.message.answer("Не удалось определить ваш профиль. Попробуйте /start.")
        return

    channels = await list_channels(uid)
    if not channels:
        await event.message.answer("У вас пока нет подключённых каналов.\nДобавьте через /newchannel.")
        return

    lines = [
        f"• {c['title']} (id {c['chat_id']}, участников: {c['members_count'] if c['members_count'] is not None else '—'})"
        for c in channels
    ]
    await event.message.answer("Ваши подключённые каналы:\n\n" + "\n".join(lines))