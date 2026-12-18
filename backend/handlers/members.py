import logging
import os
from aiogram import Router
from aiogram.types import ChatMemberUpdated
from aiogram.filters.chat_member_updated import ChatMemberUpdatedFilter, IS_NOT_MEMBER, IS_MEMBER
from database import AsyncSessionLocal
from sqlalchemy import select, update
from models import ChannelEvent, Channel, Giveaway, Participant

router = Router()

@router.chat_member(ChatMemberUpdatedFilter(IS_NOT_MEMBER >> IS_MEMBER))
async def on_user_join(event: ChatMemberUpdated):
    async with AsyncSessionLocal() as db:
        db.add(ChannelEvent(channel_id=event.chat.id, user_id=event.new_chat_member.user.id, action="join"))
        # 🚀 Прощаем хитреца, если он вернулся
        channel = await db.scalar(select(Channel).where(Channel.telegram_id == event.chat.id))
        if channel:
            # Только активные розыгрыши, где этот канал — спонсор (фильтр на стороне БД)
            gw_ids = list((await db.scalars(
                select(Giveaway.id).where(
                    Giveaway.status == "active",
                    Giveaway.sponsor_channel_ids.any(channel.id))
            )).all())
            if gw_ids:
                await db.execute(
                    update(Participant)
                    .where(Participant.user_id == event.new_chat_member.user.id, Participant.giveaway_id.in_(gw_ids))
                    .values(is_active=True)
                )
        await db.commit()

@router.chat_member(ChatMemberUpdatedFilter(IS_MEMBER >> IS_NOT_MEMBER))
async def on_user_leave(event: ChatMemberUpdated):
    async with AsyncSessionLocal() as db:
        db.add(ChannelEvent(channel_id=event.chat.id, user_id=event.new_chat_member.user.id, action="leave"))
        # 🚀 Мгновенная дисквалификация хитреца
        channel = await db.scalar(select(Channel).where(Channel.telegram_id == event.chat.id))
        if channel:
            # Только активные розыгрыши, где этот канал — спонсор (фильтр на стороне БД)
            gw_ids = list((await db.scalars(
                select(Giveaway.id).where(
                    Giveaway.status == "active",
                    Giveaway.sponsor_channel_ids.any(channel.id))
            )).all())
            if gw_ids:
                await db.execute(
                    update(Participant)
                    .where(Participant.user_id == event.new_chat_member.user.id, Participant.giveaway_id.in_(gw_ids))
                    .values(is_active=False)
                )
        await db.commit()

    try:
        import redis.asyncio as aioredis
        r = await aioredis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
        await r.delete(f"member:{event.chat.id}:{event.new_chat_member.user.id}")
    except Exception as e:
        logging.error(f"Cache invalidation error: {e}")