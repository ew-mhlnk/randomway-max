import logging
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import or_
from api.dependencies import get_user_id
from database import get_db
from models import Giveaway, Channel
router = APIRouter(tags=["Channels"])
@router.get("/channels")
async def get_channels(user_id: int = Depends(get_user_id), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Channel).where(Channel.owner_id == user_id, Channel.is_active == True))
    channels = result.scalars().all()
    def fmt_count(n):
        if not n: return "—"
        if n >= 1_000_000: return f"{n/1_000_000:.1f}M"
        if n >= 1_000: return f"{n/1_000:.1f}K"
        return str(n)
    return {"channels": [{"id": c.id, "title": c.title, "members_formatted": fmt_count(c.members_count), "has_photo": bool(c.photo_url), "photo_url": c.photo_url} for c in channels]}
@router.post("/channels/{channel_id}/sync")
async def sync_channel(channel_id: int, request: Request, user_id: int = Depends(get_user_id), db: AsyncSession = Depends(get_db)):
    channel = await db.scalar(select(Channel).where(Channel.id == channel_id, Channel.owner_id == user_id))
    if not channel: raise HTTPException(status_code=404)
    from services.max_utils import chat_public_link
    try:
        chat = await request.app.state.bot.get_chat(channel.telegram_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Бот больше не администратор этого канала")
    channel.title = (chat.get("title") or channel.title)[:255]
    channel.members_count = chat.get("participants_count")
    channel.invite_link = chat_public_link(chat)
    channel.photo_url = (chat.get("icon") or {}).get("url") or channel.photo_url
    await db.commit()
    # invite_ok=False — у канала нет публичной ссылки, участникам будет сложнее подписаться
    return {"status": "success", "invite_ok": bool(channel.invite_link)}
@router.delete("/channels/{channel_id}")
async def delete_channel(channel_id: int, request: Request, user_id: int = Depends(get_user_id), db: AsyncSession = Depends(get_db)):
    channel = await db.scalar(select(Channel).where(Channel.id == channel_id, Channel.owner_id == user_id))
    if not channel:
        return {"status": "success"}

    # Канал нельзя убрать, пока он участвует в незавершённом розыгрыше: иначе розыгрыш
    # молча потеряет условие подписки, публикацию или канал для итогов.
    used_in = await db.scalar(
        select(Giveaway.title).where(
            Giveaway.is_deleted == False,
            Giveaway.status.in_(("pending_confirmation", "pending", "active", "finalizing")),
            or_(Giveaway.sponsor_channel_ids.any(channel.id),
                Giveaway.publish_channel_ids.any(channel.id),
                Giveaway.result_channel_ids.any(channel.id),
                Giveaway.boost_channel_ids.any(channel.id)),
        ).limit(1)
    )
    if used_in:
        raise HTTPException(
            status_code=400,
            detail=f"Канал используется в розыгрыше «{used_in}». Удалить его можно после завершения или отмены розыгрыша.")

    # «Мягкое» удаление: старые розыгрыши сохраняют историю (аналитика, ссылки),
    # а если канал добавят снова — запись просто оживёт.
    channel.is_active = False
    await db.commit()
    return {"status": "success"}