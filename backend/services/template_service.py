"""backend/services/template_service.py

Логика шаблонов постов (текст + кнопка + медиа-токен).
"""
from sqlalchemy import select

from database import AsyncSessionLocal
from models import PostTemplate


async def create_template(
    owner_id: int,
    text: str,
    button_text: str = "Участвовать",
    media_token: str | None = None,
    media_type: str | None = None,
) -> dict:
    async with AsyncSessionLocal() as db:
        tpl = PostTemplate(
            owner_id=owner_id,
            text=text,
            button_text=button_text,
            media_token=media_token,
            media_type=media_type,
        )
        db.add(tpl)
        await db.commit()
        await db.refresh(tpl)
        return _to_dict(tpl)


async def get_template(owner_id: int, template_id: int) -> dict | None:
    async with AsyncSessionLocal() as db:
        tpl = await db.scalar(
            select(PostTemplate).where(
                PostTemplate.id == template_id,
                PostTemplate.owner_id == owner_id,
            )
        )
        return _to_dict(tpl) if tpl else None


async def list_templates(owner_id: int) -> list[dict]:
    async with AsyncSessionLocal() as db:
        rows = await db.scalars(
            select(PostTemplate)
            .where(PostTemplate.owner_id == owner_id)
            .order_by(PostTemplate.id.desc())
        )
        return [_to_dict(t) for t in rows]


def _to_dict(t: PostTemplate) -> dict:
    return {
        "id": t.id,
        "text": t.text,
        "media_token": t.media_token,
        "media_type": t.media_type,
        "button_text": t.button_text,
    }