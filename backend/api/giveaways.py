"""backend/api/giveaways.py

REST-эндпоинты среза №3: шаблоны постов и розыгрыши (создание/чтение).
Авторизация: Authorization: Max <launch_params>  или  Dev <token>:<user_id>.
"""
from fastapi import APIRouter, Depends, HTTPException

from api.auth import get_current_user_id
from schemas import (
    TemplateCreateSchema, TemplateOut,
    GiveawayPublishSchema, GiveawayOut,
)
from services import template_service
from services.giveaway_service import (
    create_giveaway, get_giveaway, list_giveaways, GiveawayError,
)
from services.channel_service import list_channels

router = APIRouter(tags=["giveaways"])


# ── Каналы (для мини-аппы: выбор каналов в мастере) ─────────────

@router.get("/channels")
async def api_list_channels(user_id: int = Depends(get_current_user_id)):
    return await list_channels(user_id)


# ── Шаблоны постов ──────────────────────────────────────────────

@router.post("/templates", response_model=TemplateOut)
async def api_create_template(
    body: TemplateCreateSchema,
    user_id: int = Depends(get_current_user_id),
):
    return await template_service.create_template(
        owner_id=user_id,
        text=body.text,
        button_text=body.button_text,
        media_token=body.media_token,
        media_type=body.media_type,
    )


@router.get("/templates", response_model=list[TemplateOut])
async def api_list_templates(user_id: int = Depends(get_current_user_id)):
    return await template_service.list_templates(user_id)


# ── Розыгрыши ──────────────────────────────────────────────────

@router.post("/giveaways", response_model=GiveawayOut)
async def api_create_giveaway(
    body: GiveawayPublishSchema,
    user_id: int = Depends(get_current_user_id),
):
    try:
        return await create_giveaway(creator_id=user_id, data=body)
    except GiveawayError as e:
        raise HTTPException(400, str(e))


@router.get("/giveaways", response_model=list[GiveawayOut])
async def api_list_giveaways(user_id: int = Depends(get_current_user_id)):
    return await list_giveaways(user_id)


@router.get("/giveaways/{giveaway_id}", response_model=GiveawayOut)
async def api_get_giveaway(
    giveaway_id: int,
    user_id: int = Depends(get_current_user_id),
):
    gw = await get_giveaway(creator_id=user_id, giveaway_id=giveaway_id)
    if gw is None:
        raise HTTPException(404, "Розыгрыш не найден")
    return gw