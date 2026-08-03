"""backend/services/channel_service.py

Логика работы с пользователями и каналами в БД.
Все функции сами открывают сессию и коммитят — хендлеры остаются тонкими.
Возвращаем простые типы (не ORM-объекты), чтобы не ловить DetachedInstanceError
после закрытия сессии.
"""
import logging
from sqlalchemy import select

from database import AsyncSessionLocal
from models import User, Channel


async def upsert_user(user_id: int, first_name: str = "", username: str | None = None) -> None:
    """Создать пользователя или обновить имя/username."""
    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
        if user is None:
            db.add(User(user_id=user_id, first_name=first_name or "", username=username))
        else:
            if first_name:
                user.first_name = first_name
            user.username = username
        await db.commit()


async def upsert_channel(
    chat_id: int,
    owner_id: int,
    title: str,
    username: str | None = None,
    members_count: int | None = None,
    photo_url: str | None = None,
) -> None:
    """Создать канал или обновить его данные. Помечает канал активным."""
    async with AsyncSessionLocal() as db:
        ch = await db.scalar(select(Channel).where(Channel.chat_id == chat_id))
        if ch is None:
            db.add(Channel(
                chat_id=chat_id,
                owner_id=owner_id,
                title=title,
                username=username,
                members_count=members_count,
                photo_url=photo_url,
                is_active=True,
            ))
        else:
            ch.title = title
            ch.owner_id = owner_id
            ch.username = username
            if members_count is not None:
                ch.members_count = members_count
            if photo_url is not None:
                ch.photo_url = photo_url
            ch.is_active = True
        await db.commit()


async def deactivate_channel(chat_id: int) -> None:
    """Пометить канал неактивным (бота убрали из канала)."""
    async with AsyncSessionLocal() as db:
        ch = await db.scalar(select(Channel).where(Channel.chat_id == chat_id))
        if ch:
            ch.is_active = False
            await db.commit()


async def list_channels(owner_id: int) -> list[dict]:
    """Список активных каналов пользователя (простые dict для вывода)."""
    async with AsyncSessionLocal() as db:
        rows = await db.scalars(
            select(Channel).where(
                Channel.owner_id == owner_id,
                Channel.is_active == True,  # noqa: E712
            )
        )
        return [
            {
                "chat_id": c.chat_id,
                "title": c.title,
                "members_count": c.members_count,
            }
            for c in rows
        ]