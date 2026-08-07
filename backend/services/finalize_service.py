"""backend/services/finalize_service.py

Срез №6: финализация розыгрыша.

Алгоритм (как в TG-версии, адаптирован под MAX):
  1. Розыгрыш должен быть active; статус меняем сразу (защита от двойного запуска)
  2. Кандидаты — активные участники
  3. Если есть спонсорские каналы — перепроверяем подписку каждого кандидата
     (отписавшиеся исключаются)
  4. Честный выбор: random.SystemRandom, вес = 1 + приглашения (если включены)
  5. Помечаем победителей, статус finished
  6. Публикуем результаты в result-каналы (или в каналы публикации)
  7. Закрываем кнопку на исходном посте: «🏁 Розыгрыш завершён»

Возвращает dict для отчёта создателю.
"""
import logging
import random

from sqlalchemy import select

from database import AsyncSessionLocal
from models import Giveaway, Participant, User
from services.giveaway_service import GiveawayError
from services.max_raw import check_membership, edit_message

_rng = random.SystemRandom()


def _weighted_sample(candidates: list[tuple[int, int]], k: int) -> list[int]:
    """Выбор k user_id без повторов с учётом весов. candidates: [(user_id, weight)]"""
    pool = list(candidates)
    winners: list[int] = []
    while pool and len(winners) < k:
        total = sum(w for _, w in pool)
        r = _rng.uniform(0, total)
        acc = 0.0
        for i, (uid, w) in enumerate(pool):
            acc += w
            if r <= acc:
                winners.append(uid)
                pool.pop(i)
                break
    return winners


async def finalize_giveaway(bot, creator_id: int | None, giveaway_id: int) -> dict:
    """creator_id=None — системный вызов (celery), без проверки владельца."""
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
        if gw.status != "active":
            raise GiveawayError(f"Розыгрыш в статусе «{gw.status}» — завершить можно только активный")

        # Атомарная защита от двойной финализации
        gw.status = "finishing"
        await db.commit()

    try:
        return await _do_finalize(bot, giveaway_id)
    except Exception:
        # откат статуса, чтобы можно было повторить
        async with AsyncSessionLocal() as db:
            gw = await db.get(Giveaway, giveaway_id)
            if gw and gw.status == "finishing":
                gw.status = "active"
                await db.commit()
        raise


async def _do_finalize(bot, giveaway_id: int) -> dict:
    async with AsyncSessionLocal() as db:
        gw = await db.get(Giveaway, giveaway_id)

        participants = list(await db.scalars(
            select(Participant).where(
                Participant.giveaway_id == giveaway_id,
                Participant.is_active == True,  # noqa: E712
            )
        ))
        total = len(participants)

        # Перепроверка подписки на спонсоров
        sponsor_ids = list(gw.sponsor_channel_ids or [])
        eligible: list[Participant] = []
        excluded = 0
        for p in participants:
            ok = True
            for cid in sponsor_ids:
                member = await check_membership(cid, p.user_id)
                if member is not True:
                    ok = False
                    break
            if ok:
                eligible.append(p)
            else:
                excluded += 1

        # Веса: 1 + приглашения (если включены)
        candidates = []
        for p in eligible:
            weight = 1
            if gw.use_invites:
                weight += min(p.invite_count or 0, gw.max_invites)
            candidates.append((p.user_id, weight))

        winner_ids = _weighted_sample(candidates, gw.winners_count) if candidates else []

        for p in eligible:
            if p.user_id in winner_ids:
                p.is_winner = True

        gw.status = "finished"
        gw.is_active = False
        await db.commit()

        # Данные победителей для текста
        winners_info = []
        if winner_ids:
            rows = await db.scalars(select(User).where(User.user_id.in_(winner_ids)))
            by_id = {u.user_id: u for u in rows}
            for i, uid in enumerate(winner_ids, 1):
                u = by_id.get(uid)
                name = (u.first_name if u else str(uid)) or str(uid)
                uname = f" @{u.username}" if (u and u.username) else ""
                winners_info.append(f"{i}. {name}{uname} (id {uid})")

        title = gw.title
        results_channels = list(gw.result_channel_ids or []) or list(gw.publish_channel_ids or [])
        post_mid = gw.post_message_id
        emoji, btn_text = gw.button_emoji, gw.button_text

    # ── Публикация результатов ─────────────────────────────────
    winners_block = "\n".join(winners_info) if winners_info else "Победители не определены (нет участников)"
    results_text = (
        f"🏁 Розыгрыш «{title}» завершён!\n\n"
        f"👥 Участников: {total}\n"
        f"🏆 Победители:\n{winners_block}"
    )
    posted, errors = [], []
    for chat_id in results_channels:
        try:
            await bot.send_message(chat_id=chat_id, text=results_text)
            posted.append(chat_id)
        except Exception as e:
            logging.error("Результаты в %s не отправлены: %s", chat_id, e)
            errors.append(f"канал {chat_id}: {e}")

    # ── Закрываем кнопку на исходном посте ─────────────────────
    if post_mid:
        closed_kb = [{
            "type": "inline_keyboard",
            "payload": {"buttons": [[{
                "type": "callback",
                "text": f"🏁 Розыгрыш завершён ({total})",
                "payload": f"join|{giveaway_id}",   # join-хендлер ответит «завершён»
            }]]},
        }]
        # текст поста не меняем — достаём его нельзя без хранения; PUT требует text.
        # Поэтому редактируем только если знаем текст: возьмём из шаблона.
        async with AsyncSessionLocal() as db:
            from models import PostTemplate
            gw2 = await db.get(Giveaway, giveaway_id)
            tpl = await db.get(PostTemplate, gw2.template_id) if gw2 else None
        if tpl:
            ok = await edit_message(post_mid, tpl.text, closed_kb)
            if not ok:
                logging.warning("Не удалось закрыть кнопку на посте %s", post_mid)

    return {
        "id": giveaway_id,
        "title": title,
        "total": total,
        "excluded": excluded,
        "winners": winners_info,
        "posted": posted,
        "errors": errors,
    }