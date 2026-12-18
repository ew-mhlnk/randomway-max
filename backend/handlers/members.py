"""backend/handlers/members.py — подписки и отписки в каналах-спонсорах (для аналитики
и мгновенной дисквалификации тех, кто отписался во время розыгрыша)."""
import os
import logging

from sqlalchemy import select, update

from database import AsyncSessionLocal
from models import ChannelEvent, Channel, Giveaway, Participant


async def on_member_change(update_obj: dict, joined: bool) -> None:
    chat_id = update_obj.get("chat_id")
    user_id = (update_obj.get("user") or {}).get("user_id")
    if not chat_id or not user_id:
        return
    chat_id, user_id = int(chat_id), int(user_id)

    async with AsyncSessionLocal() as db:
        channel = await db.scalar(select(Channel).where(Channel.telegram_id == chat_id))
        if not channel:
            return
        db.add(ChannelEvent(channel_id=chat_id, user_id=user_id, action="join" if joined else "leave"))
        gw_ids = list((await db.scalars(
            select(Giveaway.id).where(
                Giveaway.status == "active",
                Giveaway.sponsor_channel_ids.any(channel.id))
        )).all())
        if gw_ids:
            # Вернулся — прощаем; отписался — сразу выбывает
            await db.execute(
                update(Participant)
                .where(Participant.user_id == user_id, Participant.giveaway_id.in_(gw_ids))
                .values(is_active=joined))
        await db.commit()

    if not joined:
        try:
            import redis.asyncio as aioredis
            r = aioredis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
            await r.delete(f"member:{chat_id}:{user_id}")
            await r.aclose()
        except Exception as e:
            logging.error(f"Cache invalidation error: {e}")
