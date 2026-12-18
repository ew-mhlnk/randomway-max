import logging
import hashlib
import uvicorn
import os
import asyncio
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.types import (
    Message, InlineKeyboardMarkup, InlineKeyboardButton,
    WebAppInfo, BotCommand, Update
)
from aiogram.filters import CommandStart
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.fsm.context import FSMContext  # 🚀 Импортируем контекст состояний FSM
from api import api_router
from handlers import channels as channel_handlers
from handlers import posts as post_handlers
from handlers import callbacks as callback_handlers
from handlers import members as member_handlers

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
load_dotenv()

BOT_TOKEN      = os.getenv("BOT_TOKEN", "")
MINI_APP_URL   = os.getenv("MINI_APP_URL", "https://randomway.pro/")
WEBHOOK_URL    = os.getenv("WEBHOOK_URL", "https://api.randomway.pro")
WEBHOOK_PATH   = "/webhook"
WEBHOOK_SECRET = hashlib.sha256(BOT_TOKEN.encode()).hexdigest()[:32]

redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
storage = RedisStorage.from_url(redis_url)
bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)
dp = Dispatcher(storage=storage)
dp.include_router(channel_handlers.router)
dp.include_router(post_handlers.router)
dp.include_router(callback_handlers.router)
dp.include_router(member_handlers.router)


async def handle_check_results(message: Message, giveaway_id: int):
    """Отправляет результаты розыгрыша в личку.

    Показываем только ЗАВЕРШЁННЫЕ розыгрыши. Telegram ID победителей видит только создатель.
    """
    from database import AsyncSessionLocal
    from models import Giveaway, Participant, User
    from sqlalchemy.future import select
    from sqlalchemy import func
    from services.tg_utils import esc, tg_time

    async with AsyncSessionLocal() as db:
        giveaway = await db.scalar(select(Giveaway).where(Giveaway.id == giveaway_id))
        if not giveaway or giveaway.is_deleted:
            await message.answer("❌ Розыгрыш не найден.")
            return
        if giveaway.status != "completed":
            await message.answer("⏳ Итоги этого розыгрыша ещё не подведены.")
            return

        is_creator = message.from_user is not None and message.from_user.id == giveaway.creator_id

        total = await db.scalar(
            select(func.count(Participant.id)).where(
                Participant.giveaway_id == giveaway_id,
                Participant.is_active == True
            )
        )

        result = await db.execute(
            select(Participant, User)
            .join(User, Participant.user_id == User.telegram_id)
            .where(
                Participant.giveaway_id == giveaway_id,
                Participant.is_winner == True
            )
            .order_by(Participant.id)
        )
        winners = result.all()

        end_str = tg_time(giveaway.end_date)

        winners_lines = []
        for i, (p, u) in enumerate(winners, 1):
            uid = u.telegram_id
            id_part = f" ({uid})" if is_creator else ""
            if u.username:
                name_link = f'<a href="https://t.me/{esc(u.username)}">@{esc(u.username)}</a>{id_part}'
            elif is_creator:
                name_link = f'<a href="tg://user?id={uid}">{esc(u.first_name) or "Участник"}</a>{id_part}'
            else:
                name_link = esc(u.first_name) or "Участник"
            winners_lines.append(f"{i}. {name_link}")

        winners_text = "\n".join(winners_lines) if winners_lines else "Победители не определены"

        text = (
            f'🎁 Розыгрыш "<b>{esc(giveaway.title)}</b>"\n'
            f'👥 Кол-во участников: <b>{total or 0}</b>\n'
            f'🏆 Кол-во победителей: <b>{len(winners)}</b>\n'
            f'✅ Розыгрыш завершён: <b>{end_str}</b>\n\n'
            f'🎉 Результаты розыгрыша:\n'
            f'<b>Победители:</b>\n{winners_text}'
        )

        await message.answer(text, parse_mode="HTML", disable_web_page_preview=True)


@dp.message(CommandStart())
async def start_default(message: Message, state: FSMContext):  # 🚀 Передаем state
    # Извлекаем start параметр
    start_param = ""
    if message.text and " " in message.text:
        start_param = message.text.split(" ", 1)[1].strip()

    # 🚀 ОБРАБОТКА 1: Создание нового поста (?start=newpost)
    if start_param == "newpost":
        from handlers.posts import PostStates, NEW_POST_PROMPT
        from aiogram.types import ReplyKeyboardRemove
        await state.set_state(PostStates.waiting_for_post)
        await message.answer(NEW_POST_PROMPT, reply_markup=ReplyKeyboardRemove())
        return

    # 🚀 ОБРАБОТКА 2: Создание/добавление канала (?start=newchannel)
    if start_param == "newchannel":
        from handlers.channels import ChannelStates, _request_chat_kb
        await state.set_state(ChannelStates.waiting_for_channel)
        await message.answer(
            "💬 Пришлите <b>username</b> канала в формате @durov или перешлите сообщение "
            "из канала (например приватного), который вы хотите добавить.\n\n"
            "⚠️ Бот должен быть админом канала с правами на публикацию, редактирование сообщений "
            "и пригласительные ссылки (нужно для закрытых каналов).\n\n"
            "Для отмены нажмите 👉🏻 /cancel\n\n"
            "🔥 Вы также можете добавить канал с помощью кнопки в меню 👇🏻",
            reply_markup=_request_chat_kb()
        )
        return

    # 🚀 ОБРАБОТКА 3: Редактирование поста по ссылке (?start=editpost15)
    # Делает то же, что кнопка «Изменить» в приложении: показывает пост ровно в том виде,
    # как он уйдёт в канал (включая длинные посты с картинкой), и ждёт новый вариант.
    if start_param.startswith("editpost"):
        try:
            template_id = int(start_param.replace("editpost", ""))
            from database import AsyncSessionLocal
            from models import PostTemplate
            from sqlalchemy.future import select
            from handlers.posts import PostStates
            from services.post_sender import template_send_params
            from services.tg_utils import tg_call

            async with AsyncSessionLocal() as db:
                template = await db.scalar(
                    select(PostTemplate).where(
                        PostTemplate.id == template_id,
                        PostTemplate.owner_id == message.from_user.id
                    )
                )
            if not template:
                await message.answer("❌ Шаблон не найден или у вас нет прав на его редактирование.")
                return

            await message.answer(f"👇 Вот ваш текущий пост #{template_id}. Скопируйте его, измените и отправьте мне заново:")
            method, params = template_send_params(template, message.chat.id)
            data = await tg_call(bot, method, params)
            if not data.get("ok"):
                logging.error(f"editpost preview failed: {data}")
            await message.answer("✍️ Жду новый вариант (или нажмите /cancel для отмены).")
            await state.set_state(PostStates.waiting_for_edit)
            await state.update_data(edit_template_id=template_id, return_to="templates")
        except Exception as e:
            logging.error(f"Error editpost deep link: {e}")
            await message.answer("❌ Не удалось загрузить пост для редактирования.")
        return

    # Проверка результатов розыгрыша (оригинальный код)
    if start_param.startswith("checklot"):
        try:
            giveaway_id = int(start_param.replace("checklot", ""))
            await handle_check_results(message, giveaway_id)
        except (ValueError, Exception) as e:
            logging.error(f"checklot error: {e}")
            await message.answer("❌ Не удалось загрузить результаты.")
        return

    # Переход к розыгрышу: открываем Mini App сразу на нужном розыгрыше.
    # Обычная web_app-кнопка не передаёт start-параметр, поэтому используем прямую ссылку
    # t.me/<bot>/<app>?startapp=... — она сохраняет и номер розыгрыша, и реферальный код.
    if start_param.startswith("gw_"):
        import re
        from services.tg_utils import get_bot_username
        if not re.fullmatch(r"gw_\d+(_ref_[A-Za-z0-9]{1,20})?", start_param):
            await message.answer("❌ Ссылка на розыгрыш повреждена.")
            return
        username = await get_bot_username(bot)
        app_link = f"https://t.me/{username}/{os.getenv('MINI_APP_SHORT_NAME', 'randomway')}?startapp={start_param}"
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🎲 Участвовать в розыгрыше", url=app_link)
        ]])
        await message.answer("🎁 Нажмите кнопку, чтобы открыть розыгрыш 👇", reply_markup=kb)
        return

    # Обычный старт (оригинальный код)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="🎲 Открыть RandomWay",
            web_app=WebAppInfo(url=MINI_APP_URL)
        )
    ]])
    await message.answer(
        "👋 Привет! Я <b>RandomWay</b> — бот для честных розыгрышей.\n\nОткрыть приложение 👇",
        reply_markup=kb
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        info = await bot.get_me()
        os.environ["BOT_USERNAME"] = info.username
        app.state.bot_id = info.id
    except Exception:
        app.state.bot_id = 0
    try:
        await bot.set_my_commands([
            BotCommand(command="newchannel", description="Добавить канал или группу"),
            BotCommand(command="newpost",    description="Создать шаблон поста"),
            BotCommand(command="cancel",     description="Отменить текущее действие"),
        ])
        await bot.set_webhook(
            url=f"{WEBHOOK_URL}{WEBHOOK_PATH}",
            secret_token=WEBHOOK_SECRET,
            allowed_updates=dp.resolve_used_update_types(),
            drop_pending_updates=True,
        )
        logging.info("✅ Webhook установлен")
    except Exception as e:
        logging.error(f"Webhook setup failed: {e}")
    app.state.bot = bot
    app.state.dp  = dp
    yield
    try:
        await bot.session.close()
    except Exception:
        pass


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://randomway.pro"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "PUT", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(api_router)


async def process_update_safe(update: Update):
    try:
        await dp.feed_update(bot, update)
    except Exception as e:
        logging.error(f"❌ Ошибка при обработке вебхука: {e}", exc_info=True)


@app.post(WEBHOOK_PATH)
async def telegram_webhook(request: Request, bg_tasks: BackgroundTasks):
    secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if secret != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Invalid secret")
    update_data = await request.json()
    update = Update.model_validate(update_data)
    bg_tasks.add_task(process_update_safe, update)
    return JSONResponse({"ok": True})


@app.get("/health")
async def health():
    from database import engine
    import redis.asyncio as aioredis
    errors = {}
    try:
        async with engine.connect() as conn:
            from sqlalchemy import text
            await conn.execute(text("SELECT 1"))
    except Exception as e:
        errors["postgres"] = str(e)
    try:
        redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        r = await aioredis.from_url(redis_url, socket_connect_timeout=2)
        await r.ping()
        await r.aclose()
    except Exception as e:
        errors["redis"] = str(e)
    if errors:
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "errors": errors}
        )
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)