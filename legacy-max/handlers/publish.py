"""backend/handlers/publish.py

Срез №4:
  • /publish        — опубликовать последний черновик
  • /publish <id>   — опубликовать конкретный розыгрыш
  • нажатие «Участвовать» — пока заглушка (полноценное участие — срез №5)
"""
import logging

from maxapi import Router
from maxapi.types import MessageCreated, MessageCallback, Command

from payloads import JoinPayload
from services.publish_service import publish_giveaway
from services.giveaway_service import list_giveaways, GiveawayError
from services.participant_service import join_giveaway
from services.finalize_service import finalize_giveaway
from services.max_raw import answer_callback, edit_message, build_keyboard_raw
from database import AsyncSessionLocal
from models import Giveaway

router = Router()


@router.message_created(Command("publish"))
async def cmd_publish(event: MessageCreated):
    user = await event.fetch_from_user()
    uid = getattr(user, "user_id", None)
    if not uid:
        await event.message.answer("Не удалось определить ваш профиль. Попробуйте /start.")
        return

    # /publish 5 → конкретный id; /publish → последний черновик
    giveaway_id = None
    try:
        text = event.message.body.text or ""
        parts = text.split()
        if len(parts) > 1 and parts[1].isdigit():
            giveaway_id = int(parts[1])
    except AttributeError:
        pass

    if giveaway_id is None:
        drafts = [g for g in await list_giveaways(uid) if g["status"] in ("draft", "scheduled")]
        if not drafts:
            await event.message.answer(
                "Нет черновиков для публикации.\nСоздайте розыгрыш через /testgiveaway."
            )
            return
        giveaway_id = drafts[0]["id"]  # список отсортирован по id desc — берём последний

    try:
        result = await publish_giveaway(event.bot, creator_id=uid, giveaway_id=giveaway_id)
    except GiveawayError as e:
        await event.message.answer(f"❌ {e}")
        return

    text = (
        f"🚀 Розыгрыш «{result['title']}» опубликован!\n"
        f"Каналов: {len(result['channels'])}"
    )
    if result["errors"]:
        text += "\n\n⚠️ Ошибки:\n" + "\n".join(result["errors"])
    await event.message.answer(text)


@router.message_created(Command("finish"))
async def cmd_finish(event: MessageCreated):
    user = await event.fetch_from_user()
    uid = getattr(user, "user_id", None)
    if not uid:
        await event.message.answer("Не удалось определить ваш профиль. Попробуйте /start.")
        return

    giveaway_id = None
    try:
        parts = (event.message.body.text or "").split()
        if len(parts) > 1 and parts[1].isdigit():
            giveaway_id = int(parts[1])
    except AttributeError:
        pass

    if giveaway_id is None:
        active = [g for g in await list_giveaways(uid) if g["status"] == "active"]
        if not active:
            await event.message.answer("Нет активных розыгрышей для завершения.")
            return
        giveaway_id = active[0]["id"]

    try:
        r = await finalize_giveaway(event.bot, creator_id=uid, giveaway_id=giveaway_id)
    except GiveawayError as e:
        await event.message.answer(f"❌ {e}")
        return

    winners = "\n".join(r["winners"]) if r["winners"] else "—"
    text = (
        f"🏁 Розыгрыш «{r['title']}» завершён!\n\n"
        f"👥 Участников: {r['total']}\n"
        f"🚫 Исключено (отписались): {r['excluded']}\n"
        f"🏆 Победители:\n{winners}\n\n"
        f"Результаты опубликованы в каналах: {len(r['posted'])}"
    )
    if r["errors"]:
        text += "\n\n⚠️ Ошибки:\n" + "\n".join(r["errors"])
    await event.message.answer(text)


@router.message_callback(JoinPayload.filter())
async def on_join_click(event: MessageCallback, payload: JoinPayload):
    """Срез №5: реальное участие по кнопке."""
    cb = event.callback
    clicker = getattr(cb, "user", None)
    uid = getattr(clicker, "user_id", None)
    callback_id = getattr(cb, "callback_id", None)
    if not uid or not callback_id:
        logging.warning("JOIN: не удалось извлечь user/callback_id")
        return

    result = await join_giveaway(
        giveaway_id=payload.giveaway_id,
        user_id=uid,
        first_name=getattr(clicker, "first_name", "") or "",
        username=getattr(clicker, "username", None),
    )
    status, count = result["status"], result["count"]

    if status == "not_active":
        await answer_callback(callback_id, notification="Этот розыгрыш уже завершён или ещё не начался.")
        return

    if status == "need_subscribe":
        titles = ", ".join(result["missing"])
        await answer_callback(
            callback_id,
            notification=f"Для участия подпишитесь на: {titles} — и нажмите кнопку ещё раз.",
        )
        return

    if status == "already":
        await answer_callback(callback_id, notification="Вы уже участвуете в этом розыгрыше! 🎉")
        return

    # status == "joined": уведомление + обновляем счётчик на нажатом посте
    await answer_callback(
        callback_id,
        notification=f"✅ Вы участвуете! Вы участник №{count}",
    )

    try:
        mid = event.message.body.mid
        text = event.message.body.text
    except AttributeError:
        mid, text = None, None

    if mid and text is not None:
        async with AsyncSessionLocal() as db:
            gw = await db.get(Giveaway, payload.giveaway_id)
        if gw:
            kb = build_keyboard_raw(gw.id, gw.button_emoji, gw.button_text, count)
            ok = await edit_message(mid, text, kb)
            if not ok:
                logging.warning("Не удалось обновить счётчик на посте %s", mid)