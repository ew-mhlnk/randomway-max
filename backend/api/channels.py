import logging
import asyncio
import json
import aiohttp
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
@router.post("/channels/prepared-request-chat")
async def prepared_request_chat(request: Request, user_id: int = Depends(get_user_id)):
    bot = request.app.state.bot

    channel_rights = {
        "is_anonymous": False, "can_manage_chat": True, "can_delete_messages": True,
        "can_manage_video_chats": False, "can_restrict_members": False,
        "can_promote_members": False, "can_change_info": False,
        # Нужно для закрытых каналов: бот делает пригласительную ссылку для участников
        "can_invite_users": True, "can_post_messages": True,
        "can_edit_messages": True, "can_pin_messages": False, "can_manage_topics": False,
    }
    group_rights = {
        "is_anonymous": False, "can_manage_chat": True, "can_delete_messages": True,
        "can_manage_video_chats": False, "can_restrict_members": True,
        "can_promote_members": False, "can_change_info": False,
        "can_invite_users": True, "can_post_messages": False,
        "can_edit_messages": False, "can_pin_messages": True, "can_manage_topics": False,
    }

    url = f"https://api.telegram.org/bot{bot.token}/savePreparedKeyboardButton"

    async def _save(session, *, is_channel: bool, req_id: int, rights: dict) -> str | None:
        button_payload = {
            "text": "Выбрать канал" if is_channel else "Выбрать группу",
            "request_chat": {
                "request_id": req_id,
                "chat_is_channel": is_channel,
                "user_administrator_rights": rights,
                "bot_administrator_rights": rights,
                "bot_is_member": True,
            },
        }
        params = {"user_id": user_id, "button": json.dumps(button_payload)}
        async with session.post(url, data=params) as resp:
            result = await resp.json()
            if result.get("ok"):
                return result["result"]["id"]
            logging.error(f"TG API Error in prepared-request-chat "
                          f"({'channel' if is_channel else 'group'}): {result}")
            return None

    async with aiohttp.ClientSession() as session:
        channel_pid = await _save(session, is_channel=True,  req_id=1, rights=channel_rights)
        group_pid   = await _save(session, is_channel=False, req_id=2, rights=group_rights)

    if not channel_pid:
        raise HTTPException(status_code=400, detail="Ошибка генерации кнопки в Telegram API")

    return {
        "status": "success",
        "prepared_id": channel_pid,  # legacy: совместимость со старым фронтом
        "channel_id":  channel_pid,
        "group_id":    group_pid,
    }
@router.post("/channels/{channel_id}/sync")
async def sync_channel(channel_id: int, request: Request, user_id: int = Depends(get_user_id), db: AsyncSession = Depends(get_db)):
    channel = await db.scalar(select(Channel).where(Channel.id == channel_id, Channel.owner_id == user_id))
    if not channel: raise HTTPException(status_code=404)
    try:
        bot = request.app.state.bot
        chat = await bot.get_chat(channel.telegram_id)
        channel.members_count = await bot.get_chat_member_count(channel.telegram_id)
        channel.title = chat.title
        channel.username = getattr(chat, "username", None)
        await db.commit()
    except Exception:
        raise HTTPException(status_code=400, detail="Бот больше не админ")

    # Закрытый канал: после того как владелец дал боту право «Пригласительные ссылки»,
    # «Обновить» сразу делает ссылку для участников
    invite_ok = True
    if not channel.username and not channel.invite_link:
        from handlers.channels import _ensure_invite_link
        invite_ok = await _ensure_invite_link(request.app.state.bot, channel.telegram_id)
    return {"status": "success", "invite_ok": invite_ok}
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