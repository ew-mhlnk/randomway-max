"""backend/handlers/dispatcher.py — разбор событий вебхука MAX и вызов нужного обработчика."""
import re
import logging

from sqlalchemy import func
from sqlalchemy.future import select

from database import AsyncSessionLocal
from models import Giveaway, Participant, User
from services import fsm
from services.max_api import MaxBot, keyboard, app_button
from services.max_utils import esc, fmt_time, user_display
from services.post_sender import markup_to_html
from handlers import posts, channels, members
from handlers.common import reply, upsert_user

UPDATE_TYPES = [
    "message_created", "message_callback", "bot_started",
    "bot_added", "bot_removed", "user_added", "user_removed",
]

BOT_COMMANDS = [
    ("start", "Открыть приложение"),
    ("newchannel", "Подключить канал или группу"),
    ("newpost", "Создать пост для розыгрыша"),
    ("cancel", "Отменить текущее действие"),
]


# ── Старт и параметры ссылок ────────────────────────────────────────────────
async def send_welcome(bot: MaxBot, user_id: int) -> None:
    await reply(bot, user_id,
                "👋 Привет! Я <b>RandomWay</b> — бот для честных розыгрышей в каналах MAX.\n\n"
                "Открыть приложение 👇",
                [keyboard([[await app_button(bot, "🎲 Открыть RandomWay")]])])


async def send_results(bot: MaxBot, user_id: int, giveaway_id: int) -> None:
    """Итоги розыгрыша в личку. ID победителей видит только создатель."""
    async with AsyncSessionLocal() as db:
        g = await db.scalar(select(Giveaway).where(Giveaway.id == giveaway_id))
        if not g or g.is_deleted:
            await reply(bot, user_id, "❌ Розыгрыш не найден.")
            return
        if g.status != "completed":
            await reply(bot, user_id, "⏳ Итоги этого розыгрыша ещё не подведены.")
            return
        is_creator = user_id == g.creator_id
        total = await db.scalar(select(func.count(Participant.id)).where(
            Participant.giveaway_id == giveaway_id, Participant.is_active == True))
        rows = (await db.execute(
            select(Participant, User).join(User, Participant.user_id == User.telegram_id)
            .where(Participant.giveaway_id == giveaway_id, Participant.is_winner == True)
            .order_by(Participant.winner_place.asc().nulls_last(), Participant.id.asc()))).all()

    lines = [f"{i}. {user_display(u, with_id=is_creator)}" for i, (_, u) in enumerate(rows, 1)]
    await reply(bot, user_id,
                f'🎁 Розыгрыш «<b>{esc(g.title)}</b>»\n'
                f'👥 Участников: <b>{total or 0}</b>\n'
                f'🏆 Победителей: <b>{len(rows)}</b>\n'
                f'✅ Завершён: <b>{fmt_time(g.end_date)}</b>\n\n'
                f'<b>Победители:</b>\n' + ("\n".join(lines) or "Победители не определены"),
                disable_link_preview=True)


async def handle_start(bot: MaxBot, user_id: int, param: str) -> None:
    param = (param or "").strip()
    if param == "newpost":
        await posts.ask_new_post(bot, user_id)
    elif param == "newchannel":
        await channels.ask_channel(bot, user_id)
    elif param.startswith("editpost") and param[8:].isdigit():
        await posts.ask_edit_post(bot, user_id, int(param[8:]), "templates")
    elif param.startswith("checklot") and param[8:].isdigit():
        await send_results(bot, user_id, int(param[8:]))
    elif re.fullmatch(r"gw_\d+(_ref_[A-Za-z0-9]{1,20})?", param):
        await reply(bot, user_id, "🎁 Нажмите кнопку, чтобы открыть розыгрыш 👇",
                    [keyboard([[await app_button(bot, "🎲 Участвовать в розыгрыше", param)]])])
    else:
        await send_welcome(bot, user_id)


# ── Сообщения в личке ───────────────────────────────────────────────────────
async def on_message(bot: MaxBot, update: dict) -> None:
    message = update.get("message") or {}
    recipient = message.get("recipient") or {}
    if recipient.get("chat_type") != "dialog":
        return                                   # посты в каналах и сообщения в группах не разбираем
    sender = message.get("sender") or {}
    if sender.get("is_bot") or not sender.get("user_id"):
        return
    user_id = int(sender["user_id"])
    await upsert_user(sender)

    text = ((message.get("body") or {}).get("text") or "").strip()
    if text.startswith("/"):
        cmd, _, arg = text[1:].partition(" ")
        cmd = cmd.split("@")[0].lower()
        if cmd == "cancel":
            _, data = await fsm.get(user_id)
            await fsm.clear(user_id)
            from handlers.common import back_keyboard
            await reply(bot, user_id, "❌ Действие отменено.", [await back_keyboard(bot, data.get("return_to"))])
            return
        if cmd == "start":
            await fsm.clear(user_id)
            await handle_start(bot, user_id, arg)
            return
        if cmd == "newpost":
            await posts.ask_new_post(bot, user_id)
            return
        if cmd in ("newchannel", "newgroup"):
            await channels.ask_channel(bot, user_id)
            return

    state, data = await fsm.get(user_id)
    if state == posts.WAITING_POST:
        await posts.on_new_post(bot, user_id, message, data)
    elif state == posts.WAITING_EDIT:
        await posts.on_edit_post(bot, user_id, message, data)
    elif state == posts.WAITING_PICTURE:
        await posts.on_picture(bot, user_id, message, data)
    elif await channels.on_forward(bot, user_id, message):
        pass                                     # пересланный пост из канала — подключили канал
    elif state == channels.WAITING_CHANNEL:
        await reply(bot, user_id, "Перешлите мне пост из канала или добавьте бота в канал "
                                  "администратором.\nДля отмены — /cancel")
    else:
        await send_welcome(bot, user_id)


# ── Кнопки ──────────────────────────────────────────────────────────────────
async def _drop_buttons(bot: MaxBot, message: dict) -> None:
    """Убирает кнопки с сообщения, сохраняя его текст."""
    body = message.get("body") or {}
    mid = body.get("mid")
    if not mid:
        return
    try:
        await bot.edit_message(mid, text=markup_to_html(body.get("text") or "", body.get("markup")),
                               attachments=[])
    except Exception as e:
        logging.warning(f"drop buttons failed: {e}")


async def on_callback(bot: MaxBot, update: dict) -> None:
    cb = update.get("callback") or {}
    callback_id, payload = cb.get("callback_id"), cb.get("payload") or ""
    user = cb.get("user") or {}
    user_id = int(user.get("user_id") or 0)
    if not callback_id or not user_id:
        return
    await upsert_user(user)
    note = None

    if payload.startswith(("confirm_gw_", "cancel_gw_")):
        from services.giveaway_service import giveaway_service
        confirm = payload.startswith("confirm_gw_")
        try:
            giveaway_id = int(payload.rsplit("_", 1)[1])
            if confirm:
                title = await giveaway_service.confirm_giveaway(giveaway_id, user_id)
            else:
                title = await giveaway_service.cancel_giveaway_confirmation(giveaway_id, user_id)
        except ValueError as e:
            await bot.answer_callback(callback_id, str(e) or "Ошибка")
            return
        except Exception as e:
            logging.error(f"confirm/cancel error: {e}", exc_info=True)
            await bot.answer_callback(callback_id, "Ошибка, попробуйте ещё раз")
            return
        await bot.answer_callback(callback_id, "Готово")
        await _drop_buttons(bot, update.get("message") or {})
        if confirm:
            await reply(bot, user_id,
                        f"✅ Ваш розыгрыш «<b>{esc(title)}</b>» создан!\n\n"
                        "Управлять им можно в приложении 👇",
                        [keyboard([[await app_button(bot, "🎲 Открыть RandomWay", "p_giveaways")]])])
        else:
            await reply(bot, user_id, f"❌ Розыгрыш «<b>{esc(title)}</b>» отменён.\n\n"
                                      "Можно создать новый в приложении.")
        return

    if payload.startswith("postpic_"):
        note = await posts.on_add_picture_button(bot, user_id, payload)

    await bot.answer_callback(callback_id, note)


# ── Точка входа ─────────────────────────────────────────────────────────────
async def handle_update(bot: MaxBot, update: dict) -> None:
    kind = update.get("update_type")
    if kind == "message_created":
        await on_message(bot, update)
    elif kind == "message_callback":
        await on_callback(bot, update)
    elif kind == "bot_started":
        user = update.get("user") or {}
        if user.get("user_id"):
            await upsert_user(user)
            await fsm.clear(int(user["user_id"]))
            await handle_start(bot, int(user["user_id"]), update.get("payload") or "")
    elif kind == "bot_added":
        await upsert_user(update.get("user"))
        await channels.on_bot_added(bot, update)
    elif kind == "bot_removed":
        await channels.on_bot_removed(bot, update)
    elif kind == "user_added":
        await members.on_member_change(update, joined=True)
    elif kind == "user_removed":
        await members.on_member_change(update, joined=False)


def update_key(update: dict) -> str | None:
    """Ключ для защиты от повторной доставки одного и того же события."""
    kind = update.get("update_type")
    if kind == "message_callback":
        cid = (update.get("callback") or {}).get("callback_id")
        return f"upd:cb:{cid}" if cid else None
    if kind == "message_created":
        mid = ((update.get("message") or {}).get("body") or {}).get("mid")
        return f"upd:msg:{mid}" if mid else None
    ts = update.get("timestamp")
    if ts:
        uid = (update.get("user") or {}).get("user_id")
        return f"upd:{kind}:{update.get('chat_id')}:{uid}:{ts}"
    return None
