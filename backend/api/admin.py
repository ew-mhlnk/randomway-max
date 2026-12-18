import os
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select, update
from database import get_db
from models import User, Giveaway, Channel, Participant
from services.draw import validate_assignments

router = APIRouter(prefix="/admin", tags=["Admin"])

ADMIN_USER  = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASS  = os.getenv("ADMIN_PASSWORD", "supersecret")
# 🚀 НОВОЕ: Убран дефолтный пароль
ADMIN_TOKEN = os.getenv("ADMIN_SECRET_TOKEN")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/admin/login")


class WinnerAssignment(BaseModel):
    user_id: int
    place: int


class SetWinnersRequest(BaseModel):
    # Места, назначенные вручную. Незаполненные места при подведении итогов выберет жребий.
    assignments: List[WinnerAssignment] = []


@router.post("/login")
async def admin_login(form_data: OAuth2PasswordRequestForm = Depends()):
    if form_data.username == ADMIN_USER and form_data.password == ADMIN_PASS:
        return {"access_token": ADMIN_TOKEN, "token_type": "bearer"}
    raise HTTPException(status_code=400, detail="Неверный логин или пароль")


def verify_admin_token(token: str = Depends(oauth2_scheme)):
    # 🚀 НОВОЕ: Проверяем, что токен вообще задан
    if not ADMIN_TOKEN or token != ADMIN_TOKEN:
        raise HTTPException(status_code=403, detail="Доступ запрещен")
    return True


@router.get("/stats")
async def get_global_stats(
    is_admin: bool = Depends(verify_admin_token),
    db: AsyncSession = Depends(get_db)
):
    users_count     = await db.scalar(select(func.count(User.telegram_id)))
    giveaways_count = await db.scalar(select(func.count(Giveaway.id)))
    active_gw       = await db.scalar(
        select(func.count(Giveaway.id)).where(Giveaway.status == "active"))
    
    all_gw = (await db.scalars(select(Giveaway).order_by(Giveaway.id.desc()))).all()
    
    # 🚀 Сбор уникальных ID каналов публикации из всех розыгрышей
    all_channel_ids = set()
    for g in all_gw:
        if g.publish_channel_ids:
            all_channel_ids.update(g.publish_channel_ids)
            
    # Собираем словарь: ID канала -> {title, username}
    channels_map = {}
    if all_channel_ids:
        ch_res = await db.execute(select(Channel).where(Channel.id.in_(list(all_channel_ids))))
        for ch in ch_res.scalars().all():
            channels_map[ch.id] = {
                "title": ch.title,
                "username": ch.username  # Будет содержать юзернейм или None, если канал приватный
            }
            
    return {
        "total_users":       users_count or 0,
        "total_giveaways":   giveaways_count or 0,
        "active_giveaways":  active_gw or 0,
        "giveaways": [
            {
                "id": g.id, 
                "title": g.title, 
                "status": g.status, 
                "winners": g.winners_count,
                "end_date": g.end_date.isoformat() if g.end_date else None,
                # Формируем список каналов публикации с названиями и юзернеймами
                "publish_channels": [
                    {
                        "title": channels_map[cid]["title"],
                        "username": channels_map[cid]["username"]
                    }
                    for cid in (g.publish_channel_ids or [])
                    if cid in channels_map
                ]
            }
            for g in all_gw
        ]
    }


@router.get("/giveaways/{giveaway_id}")
async def get_giveaway_details(
    giveaway_id: int,
    is_admin: bool = Depends(verify_admin_token),
    db: AsyncSession = Depends(get_db)
):
    giveaway = await db.scalar(select(Giveaway).where(Giveaway.id == giveaway_id))
    if not giveaway:
        raise HTTPException(status_code=404, detail="Розыгрыш не найден")

    stmt = (
        select(Participant, User)
        .join(User, Participant.user_id == User.telegram_id)
        .where(Participant.giveaway_id == giveaway_id)
        .order_by(Participant.winner_place.asc().nulls_last(), Participant.id.asc())
    )
    res          = await db.execute(stmt)
    participants = res.all()

    parts_data = []
    for p, u in participants:
        parts_data.append({
            "user_id":     u.telegram_id,
            "first_name":  u.first_name,
            "username":    u.username,
            "invite_count": p.invite_count,
            "has_boosted": p.has_boosted,
            "story_clicks": 0,
            "is_active":   p.is_active,
            "is_winner":   p.is_winner,
            "winner_place": p.winner_place,
        })

    return {
        "info": {
            "id":            giveaway.id,
            "title":         giveaway.title,
            "status":        giveaway.status,
            "winners_count": giveaway.winners_count,
            "use_boosts":    giveaway.use_boosts,
            "use_invites":   giveaway.use_invites,
            "use_stories":   False,
            "use_captcha":   giveaway.use_captcha,
        },
        "participants": parts_data
    }


@router.post("/giveaways/{giveaway_id}/set-winners")
async def manual_set_winners(
    giveaway_id: int,
    payload: SetWinnersRequest,
    is_admin: bool = Depends(verify_admin_token),
    db: AsyncSession = Depends(get_db)
):
    giveaway = await db.scalar(select(Giveaway).where(Giveaway.id == giveaway_id))
    if not giveaway:
        raise HTTPException(status_code=404, detail="Розыгрыш не найден")

    if giveaway.status in ("finalizing", "cancelled"):
        raise HTTPException(status_code=409, detail="Сейчас места менять нельзя: розыгрыш "
                            + ("подводит итоги" if giveaway.status == "finalizing" else "отменён"))

    pairs = [(a.user_id, a.place) for a in payload.assignments]
    member_ids = (await db.scalars(
        select(Participant.user_id).where(Participant.giveaway_id == giveaway_id))).all()
    try:
        # Розыгрыш уже завершён — жребия больше не будет, поэтому заполнить нужно все места
        validate_assignments(pairs, giveaway.winners_count, member_ids,
                             require_all=giveaway.status == "completed")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    # Сначала освобождаем все места (иначе упрёмся в уникальность места), потом раздаём заново
    await db.execute(
        update(Participant)
        .where(Participant.giveaway_id == giveaway_id)
        .values(is_winner=False, winner_place=None)
    )
    for uid, place in pairs:
        await db.execute(
            update(Participant)
            .where(Participant.giveaway_id == giveaway_id, Participant.user_id == uid)
            .values(is_winner=True, winner_place=place)
        )
    await db.commit()

    left = giveaway.winners_count - len(pairs)
    msg = "Места сохранены."
    if left > 0:
        msg += f" Ещё {left} выберет жребий при подведении итогов."
    return {"status": "success", "message": msg}
