"""backend/schemas.py — MAX version

Pydantic-схемы REST API. Портировано с TG-версии:
  • убраны button_color / button_custom_emoji_id (в MAX их нет)
  • ID пользователей/каналов — int (MAX user_id / chat_id)
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class TemplateCreateSchema(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    media_token: Optional[str] = None
    media_type: Optional[str] = None          # "image" | "video" | None
    button_text: str = Field("Участвовать", max_length=100)


class TemplateOut(BaseModel):
    id: int
    text: str
    media_token: Optional[str] = None
    media_type: Optional[str] = None
    button_text: str


class GiveawayPublishSchema(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    template_id: int
    button_text: str = Field("Участвовать", max_length=100)
    button_emoji: str = Field("🎁", max_length=10)
    mascot_id: str = "1-duck"

    sponsor_channels: List[int] = []
    publish_channels: List[int]               # минимум один — проверяем в сервисе
    result_channels: List[int] = []

    start_immediately: bool = True
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None

    winners_count: int = Field(1, ge=1, le=100)
    use_invites: bool = False
    max_invites: int = Field(100, ge=1, le=10000)
    use_captcha: bool = False
    # use_boosts не принимаем: в MAX бустов нет


class GiveawayOut(BaseModel):
    id: int
    title: str
    status: str
    winners_count: int
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    publish_channels: List[int] = []
    sponsor_channels: List[int] = []