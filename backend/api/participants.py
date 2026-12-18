from fastapi import APIRouter, Depends, Request, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from services.max_api import MaxBot as Bot
from api.dependencies import get_user_id, check_rate_limit
from database import get_db
from schemas import JoinGiveawayRequest
from services.participant_service import participant_service

router = APIRouter(tags=["Participants"])

@router.post("/giveaways/{giveaway_id}/join")
async def join_giveaway(
    giveaway_id: int,
    request: Request,
    payload: JoinGiveawayRequest,
    user_id: int = Depends(get_user_id),
    db: AsyncSession = Depends(get_db)
):
    # --- ЗАЩИТА ОТ СПАМА ---
    if not await check_rate_limit(user_id):
        raise HTTPException(
            status_code=429, 
            detail="Слишком много попыток. Подождите пару секунд..."
        )
    # -----------------------

    bot = request.app.state.bot
    return await participant_service.join_giveaway(
        db=db,
        bot=bot,
        giveaway_id=giveaway_id,
        user_id=user_id,
        ref_code=payload.ref_code,
        payload=payload.model_dump()
    )

@router.post("/giveaways/{giveaway_id}/check-boost")
async def check_boost_endpoint(
    giveaway_id: int,
    request: Request,
    user_id: int = Depends(get_user_id),
    db: AsyncSession = Depends(get_db)
):
    bot: Bot = request.app.state.bot
    # ПРОСТО ВЫЗЫВАЕМ ПРАВИЛЬНЫЙ СЕРВИС:
    return await participant_service.check_boost(
        db=db, bot=bot, giveaway_id=giveaway_id, user_id=user_id
    )