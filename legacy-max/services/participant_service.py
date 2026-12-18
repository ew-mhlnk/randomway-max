"""backend/services/participant_service.py

Срез №5: участие в розыгрыше по нажатию кнопки.

join_giveaway(...) возвращает dict:
  status: "joined" | "already" | "not_active" | "need_subscribe" | "error"
  count:  актуальное число активных участников
  missing: [названия каналов, на которые не подписан]  (для need_subscribe)

Политика при сбое проверки подписки (None): считаем НЕ подписанным и просим
попробовать позже — честнее не пустить сейчас, чем пустить отписавшегося.
"""
import logging

from sqlalchemy import select, func

from database import AsyncSessionLocal
from models import Giveaway, Participant, User, Channel
from services.max_raw import check_membership


async def _participants_count(db, giveaway_id: int) -> int:
    return await db.scalar(
        select(func.count(Participant.id)).where(
            Participant.giveaway_id == giveaway_id,
            Participant.is_active == True,  # noqa: E712
        )
    ) or 0


async def join_giveaway(giveaway_id: int, user_id: int,
                        first_name: str = "", username: str | None = None) -> dict:
    async with AsyncSessionLocal() as db:
        gw = await db.scalar(
            select(Giveaway).where(
                Giveaway.id == giveaway_id,
                Giveaway.is_deleted == False,  # noqa: E712
            )
        )
        if gw is None or gw.status != "active":
            return {"status": "not_active", "count": 0, "missing": []}

        # Пользователь (мог никогда не писать боту)
        user = await db.get(User, user_id)
        if user is None:
            db.add(User(user_id=user_id, first_name=first_name or "", username=username))
            await db.flush()

        # Уже участвует?
        existing = await db.scalar(
            select(Participant).where(
                Participant.giveaway_id == giveaway_id,
                Participant.user_id == user_id,
            )
        )
        if existing and existing.is_active:
            count = await _participants_count(db, giveaway_id)
            await db.commit()
            return {"status": "already", "count": count, "missing": []}

        # Проверка подписки на спонсорские каналы
        missing_titles: list[str] = []
        sponsor_ids = list(gw.sponsor_channel_ids or [])
        if sponsor_ids:
            rows = await db.scalars(select(Channel).where(Channel.chat_id.in_(sponsor_ids)))
            titles = {c.chat_id: c.title for c in rows}
            for cid in sponsor_ids:
                ok = await check_membership(cid, user_id)
                if ok is not True:   # False ИЛИ None (сбой) → не пускаем
                    missing_titles.append(titles.get(cid, str(cid)))
            if missing_titles:
                count = await _participants_count(db, giveaway_id)
                await db.commit()
                return {"status": "need_subscribe", "count": count, "missing": missing_titles}

        # Записываем участника (или реактивируем)
        if existing:
            existing.is_active = True
        else:
            db.add(Participant(giveaway_id=giveaway_id, user_id=user_id))
        await db.flush()
        count = await _participants_count(db, giveaway_id)
        await db.commit()
        logging.info("JOIN ok: gw=%s user=%s count=%s", giveaway_id, user_id, count)
        return {"status": "joined", "count": count, "missing": []}