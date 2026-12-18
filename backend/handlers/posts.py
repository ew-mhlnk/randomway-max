"""backend/handlers/posts.py — приём и правка постов-шаблонов в личке с ботом."""
import json
import logging

from sqlalchemy.future import select

from database import AsyncSessionLocal
from models import PostTemplate, Giveaway
from services import fsm
from services.max_api import MaxBot, callback_button
from services.max_utils import esc
from services.post_sender import (
    MAX_TEXT, markup_to_html, extract_media, media_type_of, send_template)
from handlers.common import RETURN_PATHS, back_keyboard, reply

WAITING_POST = "waiting_for_post"
WAITING_EDIT = "waiting_for_edit"
WAITING_PICTURE = "waiting_for_picture"

NEW_POST_PROMPT = (
    "💬 Отправьте текст вашего поста (до 4000 символов).\n"
    "✨ Можно сразу приложить картинки или видео (до 10) — в канал всё уйдёт одним постом.\n"
    "Форматирование (жирный, курсив, ссылки) сохранится.\n\n"
    "Для отмены — /cancel"
)


def _content(message: dict) -> tuple[str, list, list]:
    """(текст, разметка, вложения) из сообщения. Пересланный пост тоже подходит."""
    body = message.get("body") or {}
    text, markup, atts = body.get("text") or "", body.get("markup"), body.get("attachments")
    link = message.get("link") or {}
    if not text and not atts and link.get("type") == "forward":
        fwd = link.get("message") or {}
        text, markup, atts = fwd.get("text") or "", fwd.get("markup"), fwd.get("attachments")
    return text, markup or [], atts or []


async def _parse(bot: MaxBot, user_id: int, message: dict) -> tuple[bool, str, list]:
    text, markup, atts = _content(message)
    media = extract_media(atts)
    if not text.strip() and not media:
        await reply(bot, user_id, "❌ Пришлите текст поста, можно с картинками или видео.")
        return False, "", []
    if len(text) > MAX_TEXT:
        await reply(bot, user_id, f"❌ Текст слишком длинный: <b>{len(text)}</b> симв. "
                                  f"(лимит MAX — {MAX_TEXT}). Сократите.")
        return False, "", []
    return True, markup_to_html(text, markup), media


async def _saved_keyboard(bot: MaxBot, template_id: int, return_to: str | None, offer_picture: bool):
    extra = []
    if offer_picture:
        extra.append([callback_button("🖼 Добавить картинку", f"postpic_{template_id}_{return_to or 'app'}")])
    return await back_keyboard(bot, return_to, template_id, extra)


async def ask_new_post(bot: MaxBot, user_id: int, return_to: str | None = None) -> None:
    await fsm.set(user_id, WAITING_POST, {"return_to": return_to if return_to in RETURN_PATHS else None})
    await reply(bot, user_id, NEW_POST_PROMPT)


async def ask_edit_post(bot: MaxBot, user_id: int, template_id: int, return_to: str | None = None) -> bool:
    async with AsyncSessionLocal() as db:
        tpl = await db.scalar(select(PostTemplate).where(
            PostTemplate.id == template_id, PostTemplate.owner_id == user_id))
    if not tpl:
        await reply(bot, user_id, "❌ Пост не найден или у вас нет прав на его редактирование.")
        return False
    # В MAX счётчик на кнопке обновляется правкой всего поста из шаблона, поэтому шаблон
    # розыгрыша, который уже идёт, менять нельзя — иначе изменится и опубликованный пост.
    async with AsyncSessionLocal() as db:
        busy = await db.scalar(select(Giveaway.title).where(
            Giveaway.template_id == template_id, Giveaway.is_deleted == False,
            Giveaway.status.in_(("pending", "active", "finalizing"))).limit(1))
    if busy:
        await reply(bot, user_id, f"❌ Этот пост уже используется в розыгрыше «{esc(busy)}». "
                                  "Изменить его можно после завершения розыгрыша — "
                                  "или создайте новый пост через /newpost.")
        return False
    await reply(bot, user_id, f"👇 Вот ваш текущий пост #{template_id}. Скопируйте его, измените и отправьте мне заново:")
    try:
        await send_template(bot, tpl, user_id=user_id)
    except Exception as e:
        logging.error(f"edit preview failed: {e}")
    await reply(bot, user_id, "✍️ Жду новый вариант (или нажмите /cancel для отмены).")
    await fsm.set(user_id, WAITING_EDIT, {
        "edit_template_id": template_id,
        "return_to": return_to if return_to in RETURN_PATHS else None})
    return True


async def on_new_post(bot: MaxBot, user_id: int, message: dict, data: dict) -> None:
    ok, html_text, media = await _parse(bot, user_id, message)
    if not ok:
        return
    async with AsyncSessionLocal() as db:
        tpl = PostTemplate(owner_id=user_id, text=html_text,
                           media_id=json.dumps(media) if media else None,
                           media_type=media_type_of(media))
        db.add(tpl)
        await db.commit()
        await db.refresh(tpl)
    await fsm.clear(user_id)
    return_to = data.get("return_to")
    await reply(bot, user_id, "✅ Пост сохранён!\nВернитесь в приложение 👇",
                [await _saved_keyboard(bot, tpl.id, return_to, offer_picture=not media)])


async def on_edit_post(bot: MaxBot, user_id: int, message: dict, data: dict) -> None:
    template_id, return_to = data.get("edit_template_id"), data.get("return_to")
    ok, html_text, media = await _parse(bot, user_id, message)
    if not ok:
        return
    async with AsyncSessionLocal() as db:
        tpl = await db.scalar(select(PostTemplate).where(
            PostTemplate.id == template_id, PostTemplate.owner_id == user_id))
        if not tpl:
            await fsm.clear(user_id)
            await reply(bot, user_id, "❌ Пост не найден.", [await back_keyboard(bot, return_to)])
            return
        tpl.text = html_text
        tpl.media_id = json.dumps(media) if media else None
        tpl.media_type = media_type_of(media)
        await db.commit()
    await fsm.clear(user_id)
    await reply(bot, user_id, f"✅ Пост #{template_id} обновлён!\nВернитесь в приложение 👇",
                [await _saved_keyboard(bot, template_id, return_to, offer_picture=not media)])


async def on_add_picture_button(bot: MaxBot, user_id: int, payload: str) -> str | None:
    """Нажата «🖼 Добавить картинку». Возвращает текст всплывашки (или None)."""
    parts = payload.split("_", 2)
    try:
        template_id = int(parts[1])
    except (IndexError, ValueError):
        return None
    return_to = parts[2] if len(parts) > 2 and parts[2] in RETURN_PATHS else None
    async with AsyncSessionLocal() as db:
        tpl = await db.scalar(select(PostTemplate).where(
            PostTemplate.id == template_id, PostTemplate.owner_id == user_id))
    if not tpl:
        return "Пост не найден"
    await fsm.set(user_id, WAITING_PICTURE, {"picture_template_id": template_id, "return_to": return_to})
    await reply(bot, user_id, "🖼 Пришлите картинку (можно несколько) или видео для этого поста.\n"
                              "Для отмены — /cancel")
    return None


async def on_picture(bot: MaxBot, user_id: int, message: dict, data: dict) -> None:
    _, _, atts = _content(message)
    media = extract_media(atts)
    if not media:
        await reply(bot, user_id, "❌ Нужна картинка или видео. Пришлите их или нажмите /cancel.")
        return
    template_id, return_to = data.get("picture_template_id"), data.get("return_to")
    async with AsyncSessionLocal() as db:
        tpl = await db.scalar(select(PostTemplate).where(
            PostTemplate.id == template_id, PostTemplate.owner_id == user_id))
        if not tpl:
            await fsm.clear(user_id)
            await reply(bot, user_id, "❌ Пост не найден.", [await back_keyboard(bot, return_to)])
            return
        tpl.media_id, tpl.media_type = json.dumps(media), media_type_of(media)
        await db.commit()
        await db.refresh(tpl)
    await fsm.clear(user_id)
    await reply(bot, user_id, "👇 Так пост будет выглядеть в канале:")
    try:
        await send_template(bot, tpl, user_id=user_id)
    except Exception as e:
        logging.error(f"picture preview failed: {e}")
    await reply(bot, user_id, "✅ Готово!\nВернитесь в приложение 👇",
                [await back_keyboard(bot, return_to, template_id)])
