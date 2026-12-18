import logging
from fastapi import APIRouter, Depends, Request, HTTPException
from aiogram.fsm.storage.base import StorageKey
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from api.dependencies import get_user_id
from database import get_db
from models import PostTemplate

router = APIRouter(tags=["Bot Triggers"])

@router.post("/bot/request-channel")
async def bot_request_channel(request: Request, user_id: int = Depends(get_user_id)):
    # 🚀 ФИКС: Берем жестко заданный bot_id из стейта приложения
    bot, dp, bot_id = request.app.state.bot, request.app.state.dp, request.app.state.bot_id
    from handlers.channels import ChannelStates, _request_chat_kb
    
    text = "💬 Пришлите <b>username</b> канала...\n\nДля отмены нажмите 👉🏻 /cancel\n🔥 Вы также можете добавить канал с помощью кнопки в меню 👇🏻"
    try:
        await bot.send_message(chat_id=user_id, text=text, reply_markup=_request_chat_kb())
        # Теперь бот точно будет ждать твоего ответа!
        await dp.storage.set_state(key=StorageKey(bot_id=bot_id, chat_id=user_id, user_id=user_id), state=ChannelStates.waiting_for_channel)
    except Exception as e:
        logging.error(f"request-channel error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    return {"status": "ok"}

@router.post("/bot/request-post")
async def bot_request_post(request: Request, return_to: str | None = None, user_id: int = Depends(get_user_id)):
    bot, dp, bot_id = request.app.state.bot, request.app.state.dp, request.app.state.bot_id
    from handlers.posts import PostStates, RETURN_PATHS, NEW_POST_PROMPT
    try:
        await bot.send_message(chat_id=user_id, text=NEW_POST_PROMPT)
        key = StorageKey(bot_id=bot_id, chat_id=user_id, user_id=user_id)
        await dp.storage.set_state(key=key, state=PostStates.waiting_for_post)
        # Запоминаем, на какой экран приложения вернуть человека после сохранения поста
        await dp.storage.set_data(key=key, data={"return_to": return_to if return_to in RETURN_PATHS else None})
    except Exception as e:
        logging.error(f"request-post error: {e}")
        raise HTTPException(status_code=500, detail="Не удалось написать вам в бота. Откройте бота и нажмите /start.")
    return {"status": "ok"}

@router.post("/bot/request-post-edit/{template_id}")
async def bot_request_post_edit(template_id: int, request: Request, return_to: str | None = None,
                                user_id: int = Depends(get_user_id), db: AsyncSession = Depends(get_db)):
    bot, dp, bot_id = request.app.state.bot, request.app.state.dp, request.app.state.bot_id
    from handlers.posts import PostStates, RETURN_PATHS
    from services.post_sender import template_send_params
    from services.tg_utils import tg_call

    template = await db.scalar(select(PostTemplate).where(PostTemplate.id == template_id, PostTemplate.owner_id == user_id))
    if not template:
        raise HTTPException(status_code=404, detail="Пост не найден")

    try:
        await bot.send_message(chat_id=user_id, text=f"👇 Вот ваш текущий пост #{template_id}. Скопируйте его, измените и отправьте мне заново:")

        # Отправляем сам контент — тем же способом, каким он уйдёт в канал
        method, params = template_send_params(template, user_id)
        data = await tg_call(bot, method, params)
        if not data.get("ok"):
            logging.error(f"edit-post preview failed: {data}")

        await bot.send_message(chat_id=user_id, text="✍️ Жду новый вариант (или нажмите /cancel для отмены).")

        key = StorageKey(bot_id=bot_id, chat_id=user_id, user_id=user_id)
        await dp.storage.set_state(key=key, state=PostStates.waiting_for_edit)
        await dp.storage.set_data(key=key, data={
            "edit_template_id": template_id,
            "return_to": return_to if return_to in RETURN_PATHS else None,
        })
    except Exception as e:
        logging.error(f"edit-post error: {e}")
    return {"status": "ok"}
