import re
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from api.dependencies import get_user_id
from database import get_db
from models import PostTemplate, Giveaway

router = APIRouter(tags=["Templates"])

def strip_html_tags(text: str) -> str:
    if not text: return ""
    import html
    text = re.sub(r'<tg-emoji[^>]*>(.*?)</tg-emoji>', r'\1', text)
    return html.unescape(re.sub(r'<[^>]+>', '', text))

@router.get("/templates")
async def get_templates(user_id: int = Depends(get_user_id), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(PostTemplate).where(PostTemplate.owner_id == user_id).order_by(PostTemplate.id.desc()))
    templates = result.scalars().all()
    return {"templates":[{"id": t.id, "text": t.text, "media_type": t.media_type, "button_text": t.button_text, "button_color": t.button_color, "preview": strip_html_tags(t.text)[:120] + ("..." if len(strip_html_tags(t.text)) > 120 else "")} for t in templates]}

@router.delete("/templates/{template_id}")
async def delete_template(template_id: int, user_id: int = Depends(get_user_id), db: AsyncSession = Depends(get_db)):
    t = await db.scalar(select(PostTemplate).where(PostTemplate.id == template_id, PostTemplate.owner_id == user_id))
    if not t: raise HTTPException(status_code=404)

    # Пост нужен, пока розыгрыш не опубликован и не завершён (из него делается пост в каналах).
    # После завершения или отмены розыгрыша шаблон можно удалять.
    linked = await db.scalar(select(Giveaway.title).where(
        Giveaway.template_id == template_id,
        Giveaway.is_deleted == False,
        Giveaway.status.in_(("pending_confirmation", "pending", "active", "finalizing")),
    ).limit(1))
    if linked:
        raise HTTPException(status_code=400,
                            detail=f"Пост используется в розыгрыше «{linked}». Удалить его можно после завершения или отмены розыгрыша.")

    # Завершённые розыгрыши ссылаются на шаблон — отвязываем, чтобы удаление не упало
    from sqlalchemy import update as sa_update
    await db.execute(sa_update(Giveaway).where(Giveaway.template_id == template_id).values(template_id=None))
    await db.delete(t)
    await db.commit()
    return {"status": "success"}