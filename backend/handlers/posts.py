import os
import re
import html
import uuid
import logging
from aiogram import Router, Bot, F
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    WebAppInfo, ReplyKeyboardRemove
)
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from database import AsyncSessionLocal
from models import PostTemplate
from sqlalchemy.future import select
from services.s3_service import upload_post_photo_to_s3
from services.post_sender import template_send_params
from services.tg_utils import tg_call

router = Router()
MINI_APP_URL = os.getenv("MINI_APP_URL", "https://randomway.pro/")

MAX_TEXT  = 4096
MAX_MEDIA = 1024


class PostStates(StatesGroup):
    waiting_for_post = State()
    waiting_for_edit = State()      # Состояние редактирования
    waiting_for_picture = State()   # Ждём картинку для уже сохранённого текстового поста


# Куда вернуть человека в приложении после работы с постом.
# Ключ приходит из мини-аппа, путь берём только из этого списка (никаких произвольных ссылок).
RETURN_PATHS = {
    "templates": ("templates", "🎲 Вернуться к постам"),
    "create1":   ("create/step-1", "🎲 Продолжить создание розыгрыша"),
}

NEW_POST_PROMPT = (
    "💬 Отправьте текст вашего поста.\n"
    "✨ Можно с картинкой, видео или GIF (подпись до 1024 символов).\n\n"
    "📜 Нужен длинный текст с картинкой (до 4096 символов)? "
    "Пришлите сначала текст, а потом нажмите «Добавить картинку».\n\n"
    "Для отмены — /cancel"
)


def strip_tags(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or ""))


def _tg_len(text: str) -> int:
    """Длина так, как её считает Telegram (в UTF-16: эмодзи обычно = 2)."""
    return len((text or "").encode("utf-16-le")) // 2


def _back_button(return_to: str | None = None, template_id: int | None = None) -> InlineKeyboardButton:
    path, label = RETURN_PATHS.get(return_to or "", ("", "🎲 Вернуться в приложение"))
    url = MINI_APP_URL.rstrip("/") + "/" + path
    if path and template_id:
        url += f"?tpl={template_id}"
    return InlineKeyboardButton(text=label, web_app=WebAppInfo(url=url))


def _back_kb(return_to: str | None = None, template_id: int | None = None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_back_button(return_to, template_id)]])


def _saved_kb(template_id: int, return_to: str | None, offer_picture: bool) -> InlineKeyboardMarkup:
    rows = []
    if offer_picture:
        rows.append([InlineKeyboardButton(
            text="🖼 Добавить картинку", callback_data=f"postpic_{template_id}_{return_to or 'app'}")])
    rows.append([_back_button(return_to, template_id)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _extract(message: Message) -> tuple[str, str, str | None, str | None]:
    """(html-текст, обычный текст, media_id, media_type)"""
    html_text = message.html_text or ""
    plain = message.text or message.caption or ""
    if message.photo:
        return html_text, plain, message.photo[-1].file_id, "photo"
    if message.video:
        return html_text, plain, message.video.file_id, "video"
    if message.animation:
        return html_text, plain, message.animation.file_id, "animation"
    return html_text, plain, None, None


async def _prepare_media(message: Message, plain: str, media_id: str | None,
                         media_type: str | None) -> tuple[bool, str | None]:
    """Проверяет лимиты. Возвращает (можно сохранять, media_url для длинного поста с картинкой)."""
    n = _tg_len(plain)
    if not plain and not media_id:
        await message.answer("❌ Пришлите текст, фото, видео или GIF.")
        return False, None
    if n > MAX_TEXT:
        await message.answer(f"❌ Текст слишком длинный: <b>{n}</b> симв. (лимит: {MAX_TEXT}).\nСократите.")
        return False, None
    if media_type in ("video", "animation") and n > MAX_MEDIA:
        await message.answer(
            f"❌ Для видео и GIF подпись не длиннее {MAX_MEDIA} символов (у вас <b>{n}</b>).\n"
            f"Длинный текст (до {MAX_TEXT}) можно сделать только с картинкой.")
        return False, None
    if media_type == "photo" and n > MAX_MEDIA:
        # Длинный текст + картинка: картинка уходит в хранилище и показывается большим превью над текстом
        url = await upload_post_photo_to_s3(media_id, f"{message.from_user.id}_{uuid.uuid4().hex[:12]}")
        if not url:
            await message.answer(
                f"❌ Не получилось сохранить картинку для длинного поста. "
                f"Попробуйте ещё раз чуть позже или сократите текст до {MAX_MEDIA} символов.")
            return False, None
        return True, url
    return True, None


async def _send_preview(bot: Bot, chat_id: int, template: PostTemplate) -> None:
    method, params = template_send_params(template, chat_id)
    data = await tg_call(bot, method, params)
    if not data.get("ok"):
        logging.error(f"Template preview failed: {data}")


# /cancel должен стоять ПЕРЕД обработчиками состояний, иначе текст "/cancel" сохранится как пост
@router.message(Command("cancel"))
async def cancel_action(message: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    await message.answer("❌ Действие отменено.", reply_markup=_back_kb(data.get("return_to")))


@router.message(Command("newpost"))
async def cmd_new_post(message: Message, state: FSMContext):
    await state.set_state(PostStates.waiting_for_post)
    await message.answer(NEW_POST_PROMPT, reply_markup=ReplyKeyboardRemove())


# --- Приём НОВОГО поста ---
@router.message(PostStates.waiting_for_post)
async def receive_post_content(message: Message, state: FSMContext, bot: Bot):
    html_text, plain, media_id, media_type = _extract(message)
    ok, media_url = await _prepare_media(message, plain, media_id, media_type)
    if not ok:
        return

    return_to = (await state.get_data()).get("return_to")
    async with AsyncSessionLocal() as db:
        tpl = PostTemplate(owner_id=message.from_user.id, text=html_text,
                           media_id=media_id, media_type=media_type, media_url=media_url)
        db.add(tpl)
        await db.commit()
        await db.refresh(tpl)

    await state.clear()
    if media_url:
        await message.answer("👇 Так длинный пост с картинкой будет выглядеть в канале:")
        await _send_preview(bot, message.chat.id, tpl)
    await message.answer(
        "✅ Пост сохранён!\nВернитесь в приложение 👇",
        reply_markup=_saved_kb(tpl.id, return_to, offer_picture=media_id is None))


# --- Добавление картинки к сохранённому текстовому посту ---
@router.callback_query(F.data.startswith("postpic_"))
async def on_add_picture(call: CallbackQuery, state: FSMContext):
    parts = (call.data or "").split("_", 2)
    try:
        template_id = int(parts[1])
    except (IndexError, ValueError):
        await call.answer()
        return
    return_to = parts[2] if len(parts) > 2 and parts[2] in RETURN_PATHS else None

    async with AsyncSessionLocal() as db:
        tpl = await db.scalar(select(PostTemplate).where(
            PostTemplate.id == template_id, PostTemplate.owner_id == call.from_user.id))
    if not tpl:
        await call.answer("Пост не найден", show_alert=True)
        return

    await state.set_state(PostStates.waiting_for_picture)
    await state.update_data(picture_template_id=template_id, return_to=return_to)
    await call.message.answer("🖼 Пришлите одну картинку для этого поста.\nДля отмены — /cancel")
    await call.answer()


@router.message(PostStates.waiting_for_picture)
async def receive_post_picture(message: Message, state: FSMContext, bot: Bot):
    if not message.photo:
        await message.answer("❌ Нужна именно картинка (фото). Пришлите её или нажмите /cancel.")
        return
    data = await state.get_data()
    template_id, return_to = data.get("picture_template_id"), data.get("return_to")
    file_id = message.photo[-1].file_id

    async with AsyncSessionLocal() as db:
        tpl = await db.scalar(select(PostTemplate).where(
            PostTemplate.id == template_id, PostTemplate.owner_id == message.from_user.id))
        if not tpl:
            await state.clear()
            await message.answer("❌ Пост не найден.", reply_markup=_back_kb(return_to))
            return

        media_url = None
        if _tg_len(strip_tags(tpl.text)) > MAX_MEDIA:
            media_url = await upload_post_photo_to_s3(file_id, f"{message.from_user.id}_{uuid.uuid4().hex[:12]}")
            if not media_url:
                await message.answer("❌ Не получилось сохранить картинку. Попробуйте ещё раз чуть позже.")
                return
        tpl.media_id, tpl.media_type, tpl.media_url = file_id, "photo", media_url
        await db.commit()
        await db.refresh(tpl)

    await state.clear()
    await message.answer("👇 Так пост будет выглядеть в канале:")
    await _send_preview(bot, message.chat.id, tpl)
    await message.answer("✅ Картинка добавлена!\nВернитесь в приложение 👇",
                         reply_markup=_back_kb(return_to, tpl.id))


# --- Приём ОБНОВЛЕНИЯ существующего поста ---
@router.message(PostStates.waiting_for_edit)
async def edit_post_content(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    template_id, return_to = data.get("edit_template_id"), data.get("return_to")

    html_text, plain, media_id, media_type = _extract(message)
    ok, media_url = await _prepare_media(message, plain, media_id, media_type)
    if not ok:
        return

    async with AsyncSessionLocal() as db:
        existing = await db.scalar(select(PostTemplate).where(
            PostTemplate.id == template_id, PostTemplate.owner_id == message.from_user.id))
        if not existing:
            await state.clear()
            await message.answer("❌ Пост не найден.", reply_markup=_back_kb(return_to))
            return
        existing.text = html_text
        existing.media_id = media_id
        existing.media_type = media_type
        existing.media_url = media_url
        await db.commit()
        await db.refresh(existing)

    await state.clear()
    if media_url:
        await message.answer("👇 Так длинный пост с картинкой будет выглядеть в канале:")
        await _send_preview(bot, message.chat.id, existing)
    await message.answer(
        f"✅ Шаблон #{template_id} успешно обновлён!\nВернитесь в приложение 👇",
        reply_markup=_saved_kb(template_id, return_to, offer_picture=media_id is None))
