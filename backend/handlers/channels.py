import logging
import os
import asyncio

from aiogram import Router, Bot, F
from aiogram.types import (
    Message, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo,
    ReplyKeyboardMarkup, KeyboardButton, KeyboardButtonRequestChat,
    ChatAdministratorRights, ReplyKeyboardRemove
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from sqlalchemy.future import select
from database import AsyncSessionLocal
from models import Channel
from services.s3_service import upload_tg_avatar_to_s3
from services.tg_utils import esc, is_chat_admin, ADMIN_STATUSES


class ChannelOwnedByAnother(Exception):
    """Канал уже добавлен другим действующим администратором."""

router = Router()
MINI_APP_URL = os.getenv("MINI_APP_URL", "https://randomway.pro/")


class ChannelStates(StatesGroup):
    waiting_for_channel = State()


def _back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="🎲 Вернуться в приложение",
            web_app=WebAppInfo(url=MINI_APP_URL)
        )
    ]])


def _request_chat_kb() -> ReplyKeyboardMarkup:
    channel_rights = ChatAdministratorRights(
        is_anonymous=False, can_manage_chat=True, can_post_messages=True,
        can_edit_messages=True, can_delete_messages=True,
        can_manage_video_chats=False, can_restrict_members=False,
        can_promote_members=False, can_change_info=False,
        can_invite_users=True, can_post_stories=False,  # для ссылки в закрытый канал
        can_edit_stories=False, can_delete_stories=False
    )
    group_rights = ChatAdministratorRights(
        is_anonymous=False, can_manage_chat=True, can_delete_messages=True,
        can_restrict_members=True, can_invite_users=True, can_pin_messages=True,
        can_manage_video_chats=False, can_promote_members=False,
        can_change_info=False, can_post_stories=False,
        can_edit_stories=False, can_delete_stories=False
    )
    return ReplyKeyboardMarkup(
        keyboard=[[
            KeyboardButton(
                text="📁 Добавить канал",
                request_chat=KeyboardButtonRequestChat(
                    request_id=1, chat_is_channel=True,
                    user_administrator_rights=channel_rights,
                    bot_administrator_rights=channel_rights
                )
            ),
            KeyboardButton(
                text="💬 Добавить группу",
                request_chat=KeyboardButtonRequestChat(
                    request_id=2, chat_is_channel=False,
                    user_administrator_rights=group_rights,
                    bot_administrator_rights=group_rights
                )
            )
        ]],
        resize_keyboard=True,
        is_persistent=True
    )


async def _update_photo_in_background(channel_telegram_id: int, photo_id: str) -> None:
    """Загружает фото в S3 и обновляет запись в БД. Запускается в фоне."""
    try:
        photo_url = await upload_tg_avatar_to_s3(photo_id, channel_telegram_id)
        if not photo_url:
            return
        async with AsyncSessionLocal() as db:
            channel = await db.scalar(
                select(Channel).where(Channel.telegram_id == channel_telegram_id)
            )
            if channel:
                channel.photo_url = photo_url
                await db.commit()
    except Exception as e:
        logging.error(f"Background photo update failed for {channel_telegram_id}: {e}")


INVITE_RIGHT_WARNING = (
    "\n\n⚠️ Это закрытый канал, а у бота нет права <b>«Пригласительные ссылки»</b> "
    "(«Добавление участников»). Без него участники не смогут подписаться через розыгрыш.\n"
    "Откройте канал → Администраторы → бот → включите это право, затем нажмите "
    "«Обновить» у канала в приложении."
)


async def _ensure_invite_link(bot, chat_id: int) -> bool:
    """Создаёт и запоминает пригласительную ссылку бота для закрытого чата.
    False — у бота нет права приглашать (ссылку сделать нельзя)."""
    async with AsyncSessionLocal() as db:
        ch = await db.scalar(select(Channel).where(Channel.telegram_id == chat_id))
        if not ch:
            return False
        if ch.username or ch.invite_link:
            return True
        try:
            link = await bot.create_chat_invite_link(chat_id=chat_id, name="RandomWay")
        except Exception as e:
            logging.warning(f"Нет права создавать ссылку в {chat_id}: {e}")
            return False
        ch.invite_link = link.invite_link
        await db.commit()
        return True


async def _save_chat(chat_id: int, owner_id: int, bot: Bot) -> tuple[bool, str, int]:
    """
    Сохраняет канал в БД. Фото НЕ ждём — запускаем загрузку в фоне после коммита.
    Возвращает (is_new, title, members_count, нужно ли дать боту право на ссылки).
    """
    chat  = await bot.get_chat(chat_id)
    count = await bot.get_chat_member_count(chat_id)
    photo_id = chat.photo.small_file_id if chat.photo else None

    async with AsyncSessionLocal() as db:
        existing = await db.scalar(
            select(Channel).where(Channel.telegram_id == chat.id)
        )
        if existing:
            # Чужой канал не «перехватываем»: владелец меняется, только если прежний
            # владелец больше не администратор этого канала.
            if existing.owner_id != owner_id and existing.is_active \
                    and await is_chat_admin(bot, chat.id, existing.owner_id):
                raise ChannelOwnedByAnother()
            existing.title         = chat.title
            existing.username      = getattr(chat, "username", None)
            existing.members_count = count
            existing.photo_file_id = photo_id
            existing.is_active     = True
            existing.owner_id      = owner_id
            await db.commit()
            is_new = False
        else:
            db.add(Channel(
                telegram_id=chat.id, owner_id=owner_id, title=chat.title,
                username=getattr(chat, "username", None),
                members_count=count, photo_file_id=photo_id,
            ))
            await db.commit()
            is_new = True

    # Закрытый канал/группа без @username: участникам нужна пригласительная ссылка бота.
    # Проверяем сразу, чтобы владелец узнал о нехватке прав сейчас, а не от участников.
    needs_invite_right = False
    if not getattr(chat, "username", None):
        needs_invite_right = not await _ensure_invite_link(bot, chat.id)

    # 🔥 Запускаем загрузку фото в фоне — пользователь уже получит ответ
    if photo_id:
        asyncio.create_task(_update_photo_in_background(chat.id, photo_id))

    return is_new, chat.title, count, needs_invite_right


# ── /newchannel ───────────────────────────────────────────────────────────────
@router.message(Command("newchannel"))
async def cmd_new_channel(message: Message, state: FSMContext):
    await state.set_state(ChannelStates.waiting_for_channel)
    await message.answer(
        "💬 Пришлите <b>username</b> канала в формате @durov или перешлите сообщение "
        "из канала (например приватного), который вы хотите добавить.\n\n"
        "⚠️ Бот должен быть админом канала с правами на публикацию, редактирование сообщений "
        "и пригласительные ссылки (нужно для закрытых каналов).\n\n"
        "Для отмены нажмите 👉🏻 /cancel\n\n"
        "🔥 Вы также можете добавить канал с помощью кнопки в меню "
        "(это удобно - бот сам добавится в админы с нужными правами) 👇🏻",
        reply_markup=_request_chat_kb()
    )


# ── СРАБАТЫВАЕТ, КОГДА ЮЗЕР ВЫБРАЛ КАНАЛ В ОКНЕ ─────────────────────────────
@router.message(F.chat_shared)
async def on_chat_shared(message: Message, bot: Bot, state: FSMContext):
    chat_id = message.chat_shared.chat_id

    # Убираем клавиатуру сразу — без sleep, без лишних сообщений
    await message.answer("⏳ Проверяем права...", reply_markup=ReplyKeyboardRemove())

    try:
        # Проверяем права ДО сохранения — быстро (~100мс)
        me = await bot.get_me()
        member = await bot.get_chat_member(chat_id=chat_id, user_id=me.id)
        if member.status not in ADMIN_STATUSES:
            await message.answer(
                "❌ Бот ещё не администратор в этом канале.\n"
                "Сделайте его админом или используйте кнопки меню ниже 👇",
                reply_markup=_request_chat_kb()
            )
            return

        # Добавить канал может только его администратор — иначе любой мог бы «забрать» чужой канал
        if not await is_chat_admin(bot, chat_id, message.from_user.id):
            await message.answer(
                "❌ Добавить канал может только его администратор.\n"
                "Если вы админ — попробуйте ещё раз через кнопку меню 👇",
                reply_markup=_request_chat_kb()
            )
            return

        chat = await bot.get_chat(chat_id)
        is_new, title, count, needs_right = await _save_chat(chat.id, message.from_user.id, bot)
        kind = "Канал" if chat.type == "channel" else "Группа"

        await state.clear()
        await message.answer(
            f"🎉 {kind} <b>{esc(title)}</b> успешно добавлен!\n"
            f"👥 Участников: <b>{count:,}</b>\n\n"
            "Вернитесь в приложение — он уже в списке."
            + (INVITE_RIGHT_WARNING if needs_right else ""),
            reply_markup=_back_kb()
        )
    except ChannelOwnedByAnother:
        await message.answer(
            "ℹ️ Этот канал уже добавлен другим администратором.\n"
            "Розыгрыши в нём может создавать тот, кто его добавил.",
            reply_markup=_back_kb()
        )
    except Exception as e:
        logging.error(f"Ошибка в chat_shared: {e}")
        await message.answer(
            "❌ Ошибка при добавлении. Убедитесь, что вы подтвердили права для бота.\n"
            "Попробуйте снова 👇",
            reply_markup=_request_chat_kb()
        )


# ── СРАБАТЫВАЕТ, ЕСЛИ ЮЗЕР СКИНУЛ @USERNAME ИЛИ ПЕРЕСЛАЛ СООБЩЕНИЕ ──────────
@router.message(ChannelStates.waiting_for_channel)
async def process_manual_channel(message: Message, state: FSMContext, bot: Bot):
    chat_id = None

    if message.forward_origin and hasattr(message.forward_origin, "chat"):
        chat_id = message.forward_origin.chat.id
    elif message.text and message.text.startswith("@"):
        chat_id = message.text.strip()

    if not chat_id:
        return

    await message.answer("🔍 Проверяем права...", reply_markup=ReplyKeyboardRemove())

    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(chat_id=chat_id, user_id=me.id)

        if member.status not in ADMIN_STATUSES:
            await message.answer(
                "❌ Бот ещё не администратор в этом канале.\n"
                "Сделайте его админом или используйте кнопки меню ниже 👇",
                reply_markup=_request_chat_kb()
            )
            return

        # Добавить канал может только его администратор — иначе любой мог бы «забрать» чужой канал
        if not await is_chat_admin(bot, chat_id, message.from_user.id):
            await message.answer(
                "❌ Добавить канал может только его администратор.\n"
                "Если вы админ — попробуйте ещё раз через кнопку меню 👇",
                reply_markup=_request_chat_kb()
            )
            return

        is_new, title, count, needs_right = await _save_chat(chat_id, message.from_user.id, bot)
        await state.clear()
        await message.answer(
            f"🎉 <b>{esc(title)}</b> успешно добавлен!\n"
            f"👥 Участников: <b>{count:,}</b>\n\n"
            "Вернитесь в приложение 👇"
            + (INVITE_RIGHT_WARNING if needs_right else ""),
            reply_markup=_back_kb()
        )
    except ChannelOwnedByAnother:
        await message.answer(
            "ℹ️ Этот канал уже добавлен другим администратором.\n"
            "Розыгрыши в нём может создавать тот, кто его добавил.",
            reply_markup=_back_kb()
        )
    except Exception as e:
        logging.error(f"process_manual error: {e}")
        await message.answer(
            "❌ Бот не имеет доступа к этому каналу.\n"
            "Попробуйте добавить через меню 👇",
            reply_markup=_request_chat_kb()
        )


# ── /cancel ───────────────────────────────────────────────────────────────────
@router.message(Command("cancel"), ChannelStates.waiting_for_channel)
async def cancel_channel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Добавление отменено.", reply_markup=ReplyKeyboardRemove())
    await message.answer("Вы можете вернуться в приложение.", reply_markup=_back_kb())