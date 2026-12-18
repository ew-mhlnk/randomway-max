"""backend/handlers/common.py — общее для обработчиков бота MAX."""
import logging

from sqlalchemy.dialects.postgresql import insert

from database import AsyncSessionLocal
from models import User
from services.max_api import MaxBot, keyboard, app_button

# Куда вернуть человека в приложении. Ключ приходит из мини-аппа, параметр запуска
# берём только из этого списка. Мини-апп по параметру p_... открывает нужный экран.
RETURN_PATHS = {
    "templates": ("p_templates", "🎲 Вернуться к постам"),
    "create1":   ("p_create1", "🎲 Продолжить создание розыгрыша"),
}


async def back_keyboard(bot: MaxBot, return_to: str | None = None,
                        template_id: int | None = None, extra_rows: list | None = None) -> dict:
    start, label = RETURN_PATHS.get(return_to or "", (None, "🎲 Вернуться в приложение"))
    if start and template_id:
        start += f"_tpl{template_id}"
    rows = list(extra_rows or [])
    rows.append([await app_button(bot, label, start)])
    return keyboard(rows)


async def reply(bot: MaxBot, user_id: int, text: str, attachments: list | None = None, **kw) -> dict:
    """Сообщение человеку в личку. Ошибки только пишем в лог — обработчик не должен падать."""
    try:
        return await bot.send_message(user_id=user_id, text=text, attachments=attachments, **kw)
    except Exception as e:
        logging.error(f"reply to {user_id} failed: {e}")
        return {}


async def upsert_user(user: dict | None) -> None:
    """Каждый, кто пишет боту или добавляет его в канал, должен быть в таблице users
    (на неё ссылаются каналы, посты и розыгрыши)."""
    if not user or not user.get("user_id") or user.get("is_bot"):
        return
    first = (user.get("first_name") or user.get("name") or "")[:255]
    username = (user.get("username") or None)
    try:
        async with AsyncSessionLocal() as db:
            stmt = insert(User).values(telegram_id=int(user["user_id"]), first_name=first, username=username)
            stmt = stmt.on_conflict_do_update(
                index_elements=["telegram_id"],
                set_=dict(first_name=stmt.excluded.first_name, username=stmt.excluded.username))
            await db.execute(stmt)
            await db.commit()
    except Exception as e:
        logging.error(f"upsert_user failed: {e}")
