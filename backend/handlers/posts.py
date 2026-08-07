"""backend/handlers/posts.py

Создание шаблонов постов через бота (как /newpost в TG-версии):
  • /newpost  — бот переходит в режим ожидания текста, следующий текст сохраняется
  • /cancel   — выйти из режима
  • /myposts  — список сохранённых шаблонов
  • /testgiveaway — ВРЕМЕННАЯ команда для проверки среза №3:
        создаёт черновик розыгрыша из последнего шаблона и первого канала.
        Уберём, когда появится мини-аппа.

FSM: maxapi MemoryContext (стейт в памяти процесса). Для одного uvicorn-процесса
этого достаточно; при масштабировании перейдём на RedisContext.
"""
import logging
from datetime import datetime, timedelta, timezone

from maxapi import Router
from maxapi.context import MemoryContext, State, StatesGroup
from maxapi.types import MessageCreated, Command

from services.template_service import create_template, list_templates
from services.channel_service import list_channels
from services.giveaway_service import create_giveaway, GiveawayError
from schemas import GiveawayPublishSchema

router = Router()


class PostStates(StatesGroup):
    waiting_for_post = State()


@router.message_created(Command("newpost"))
async def cmd_newpost(event: MessageCreated, context: MemoryContext):
    await context.set_state(PostStates.waiting_for_post)
    await event.message.answer(
        "💬 Отправьте текст вашего поста для розыгрыша.\n"
        "Для отмены — /cancel"
    )


@router.message_created(Command("cancel"))
async def cmd_cancel(event: MessageCreated, context: MemoryContext):
    await context.clear()
    await event.message.answer("Действие отменено.")


@router.message_created(Command("myposts"))
async def cmd_myposts(event: MessageCreated):
    user = await event.fetch_from_user()
    uid = getattr(user, "user_id", None)
    if not uid:
        await event.message.answer("Не удалось определить ваш профиль. Попробуйте /start.")
        return
    templates = await list_templates(uid)
    if not templates:
        await event.message.answer("У вас пока нет шаблонов постов.\nСоздайте через /newpost.")
        return
    lines = []
    for t in templates[:10]:
        preview = t["text"][:60] + ("…" if len(t["text"]) > 60 else "")
        lines.append(f"#{t['id']}: {preview}")
    await event.message.answer("Ваши шаблоны постов:\n\n" + "\n".join(lines))


@router.message_created(Command("testgiveaway"))
async def cmd_testgiveaway(event: MessageCreated):
    """ВРЕМЕННО: создать черновик розыгрыша из последнего поста и первого канала."""
    user = await event.fetch_from_user()
    uid = getattr(user, "user_id", None)
    if not uid:
        await event.message.answer("Не удалось определить ваш профиль. Попробуйте /start.")
        return

    templates = await list_templates(uid)
    if not templates:
        await event.message.answer("Сначала создайте пост через /newpost.")
        return
    channels = await list_channels(uid)
    if not channels:
        await event.message.answer("Сначала подключите канал через /newchannel.")
        return

    # Аргументы: /testgiveaway [минут_до_конца] [sponsor]
    #   /testgiveaway            → 24 часа, без спонсора
    #   /testgiveaway 5          → завершение через 5 минут (тест авто-финализации)
    #   /testgiveaway 5 sponsor  → + второй канал как спонсорский (тест подписки)
    minutes = 24 * 60
    with_sponsor = False
    try:
        parts = (event.message.body.text or "").lower().split()
        for p in parts[1:]:
            if p.isdigit():
                minutes = max(1, int(p))
            elif p == "sponsor":
                with_sponsor = True
    except AttributeError:
        pass

    sponsor_channels = []
    sponsor_title = None
    if with_sponsor:
        if len(channels) < 2:
            await event.message.answer(
                "Для теста спонсора нужно минимум 2 канала. Подключите второй через /newchannel."
            )
            return
        sponsor_channels = [channels[1]["chat_id"]]
        sponsor_title = channels[1]["title"]

    data = GiveawayPublishSchema(
        title=f"Тестовый розыгрыш {datetime.now(timezone.utc):%d.%m %H:%M}",
        template_id=templates[0]["id"],
        publish_channels=[channels[0]["chat_id"]],
        sponsor_channels=sponsor_channels,
        end_date=datetime.now(timezone.utc) + timedelta(minutes=minutes),
        winners_count=1,
    )
    try:
        gw = await create_giveaway(creator_id=uid, data=data)
    except GiveawayError as e:
        await event.message.answer(f"❌ {e}")
        return

    end_h = f"через {minutes} мин" if minutes < 60 else f"через {minutes // 60} ч"
    text = (
        f"✅ Черновик розыгрыша создан!\n\n"
        f"ID: {gw['id']}\n"
        f"Название: {gw['title']}\n"
        f"Статус: {gw['status']}\n"
        f"Пост: #{templates[0]['id']}\n"
        f"Канал: {channels[0]['title']}\n"
        f"Завершение: {end_h}"
    )
    if sponsor_title:
        text += f"\nСпонсор: {sponsor_title} (участие только с подпиской)"
    await event.message.answer(text)


@router.message_created()
async def catch_post_text(event: MessageCreated, context: MemoryContext):
    """Ловит текст, когда пользователь в режиме создания поста.
    ВАЖНО: этот хендлер без фильтров — он должен быть зарегистрирован ПОСЛЕДНИМ,
    чтобы не перехватывать команды."""
    state = await context.get_state()
    if state != PostStates.waiting_for_post:
        return  # не наш случай — пусть событие уйдёт дальше/проигнорируется

    text = None
    try:
        text = event.message.body.text
    except AttributeError:
        pass
    if not text or not text.strip():
        await event.message.answer("Пришлите, пожалуйста, текст поста (или /cancel).")
        return

    user = await event.fetch_from_user()
    uid = getattr(user, "user_id", None)
    if not uid:
        await event.message.answer("Не удалось определить ваш профиль. Попробуйте /start.")
        return

    tpl = await create_template(owner_id=uid, text=text.strip())
    await context.clear()
    await event.message.answer(
        f"✅ Пост #{tpl['id']} сохранён!\n\n"
        f"Посмотреть все посты — /myposts\n"
        f"Создать тестовый розыгрыш — /testgiveaway"
    )