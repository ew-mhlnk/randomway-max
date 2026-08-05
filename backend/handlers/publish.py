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


@router.message_callback(JoinPayload.filter())
async def on_join_click(event: MessageCallback, payload: JoinPayload):
    """Заглушка среза №4: фиксируем нажатие, участие реализуем в срезе №5."""
    logging.info("JOIN click: giveaway_id=%s from callback", payload.giveaway_id)
    try:
        logging.info("callback dump: %s", event.model_dump())
    except Exception:
        pass
    await event.answer(
        notification=f"Приём заявок скоро откроется! (розыгрыш #{payload.giveaway_id})"
    )