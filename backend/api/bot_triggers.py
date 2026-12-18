"""backend/api/bot_triggers.py — мини-приложение просит бота написать человеку в личку."""
import logging
from fastapi import APIRouter, Depends, Request, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from api.dependencies import get_user_id
from database import get_db

router = APIRouter(tags=["Bot Triggers"])

NOT_STARTED = "Не удалось написать вам в бота. Откройте чат с ботом и нажмите «Начать»."


@router.post("/bot/request-channel")
async def bot_request_channel(request: Request, user_id: int = Depends(get_user_id)):
    from handlers.channels import ask_channel
    try:
        await ask_channel(request.app.state.bot, user_id)
    except Exception as e:
        logging.error(f"request-channel error: {e}")
        raise HTTPException(status_code=500, detail=NOT_STARTED)
    return {"status": "ok"}


@router.post("/bot/request-post")
async def bot_request_post(request: Request, return_to: str | None = None, user_id: int = Depends(get_user_id)):
    from handlers.posts import ask_new_post
    try:
        await ask_new_post(request.app.state.bot, user_id, return_to)
    except Exception as e:
        logging.error(f"request-post error: {e}")
        raise HTTPException(status_code=500, detail=NOT_STARTED)
    return {"status": "ok"}


@router.post("/bot/request-post-edit/{template_id}")
async def bot_request_post_edit(template_id: int, request: Request, return_to: str | None = None,
                                user_id: int = Depends(get_user_id), db: AsyncSession = Depends(get_db)):
    from handlers.posts import ask_edit_post
    try:
        ok = await ask_edit_post(request.app.state.bot, user_id, template_id, return_to)
    except Exception as e:
        logging.error(f"edit-post error: {e}")
        raise HTTPException(status_code=500, detail=NOT_STARTED)
    if not ok:
        raise HTTPException(status_code=404, detail="Пост не найден")
    return {"status": "ok"}
