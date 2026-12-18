"""backend/services/giveaway_service.py"""
import os
import asyncio
import logging
from datetime import datetime, timezone, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import NullPool
from sqlalchemy.future import select
from sqlalchemy import func, update
from fastapi import HTTPException
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from database import AsyncSessionLocal, DATABASE_URL
from models import Giveaway, GiveawayPost, PostTemplate, Channel, Participant, User
from repositories.giveaway_repo import giveaway_repo
from repositories.participant_repo import participant_repo
from repositories.channel_repo import channel_repo
from services.post_sender import template_send_params
from services.draw import participant_weight, weighted_order, pick_winners
from services.tg_utils import tg_time, esc, giveaway_link, get_bot_username, is_chat_admin, check_member, tg_call
from celery_app import celery

celery_engine = create_async_engine(DATABASE_URL, poolclass=NullPool, echo=False)
CelerySessionLocal = async_sessionmaker(bind=celery_engine, expire_on_commit=False)

BUTTON_STYLE_MAP: dict[str, str | None] = {
    "default": None,
    "green": "success",
    "red": "danger",
    "blue": "primary",
}

# ── Ограничения формы создания ───────────────────────────────────────────────
MAX_TITLE_LEN = 100
MAX_BUTTON_TEXT_LEN = 50
MAX_WINNERS = 100
MAX_INVITES = 1000
MAX_CHANNELS_PER_LIST = 20
MAX_DURATION = timedelta(days=366)

FINISHED_BUTTON_TEXT = "Розыгрыш завершён"
FINALIZE_LOCK_TTL = 30 * 60


def _redis():
    """Отдельный клиент на вызов: Celery-задачи живут каждая в своём event loop."""
    import redis.asyncio as aioredis
    return aioredis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _button_base_text(giveaway: Giveaway) -> str:
    if giveaway.button_custom_emoji_id:
        return giveaway.button_text
    emoji = (giveaway.button_color_emoji or "").strip()
    return f"{emoji} {giveaway.button_text}" if emoji else giveaway.button_text


def build_join_button(giveaway: Giveaway, url: str, count: int = 0, with_icon: bool = True) -> dict:
    """Единая сборка кнопки «Участвовать» — для превью, публикации и обновления счётчика."""
    base = _button_base_text(giveaway)
    btn: dict = {"text": f"{base} ({count})" if count > 0 else base, "url": url}
    style = BUTTON_STYLE_MAP.get(giveaway.button_color)
    if style:
        btn["style"] = style
    if with_icon and giveaway.button_custom_emoji_id:
        btn["icon_custom_emoji_id"] = giveaway.button_custom_emoji_id
    return btn


async def _call_with_button(bot: Bot, method: str, params: dict, giveaway: Giveaway,
                            url: str, count: int) -> dict:
    """Вызов с кнопкой. Кастомный эмодзи на кнопке доступен не всем ботам и не во всех
    чатах — если Telegram его отклонил, повторяем без него, чтобы пост/счётчик не терялись."""
    params = {**params, "reply_markup": {"inline_keyboard": [[build_join_button(giveaway, url, count)]]}}
    data = await tg_call(bot, method, params)
    if not data.get("ok") and giveaway.button_custom_emoji_id \
            and "not modified" not in str(data.get("description", "")).lower():
        params["reply_markup"] = {"inline_keyboard": [[build_join_button(giveaway, url, count, with_icon=False)]]}
        data = await tg_call(bot, method, params)
    return data


async def _send_post(bot: Bot, chat_id: int, template: PostTemplate, giveaway: Giveaway,
                     url: str, count: int = 0) -> int | None:
    method, params = template_send_params(template, chat_id)
    data = await _call_with_button(bot, method, params, giveaway, url, count)
    if data.get("ok"):
        return data["result"].get("message_id")
    logging.error(f"Telegram API Error ({method} to {chat_id}): {data}")
    return None


class SubscriptionChecker:
    """Проверка подписки на все каналы-спонсоры для одного кандидата.

    Если канал вообще перестал отвечать (например, бота убрали из админов), после
    нескольких ошибок подряд без единого успешного ответа мы перестаём его проверять —
    иначе розыгрыш остался бы совсем без победителей.
    """
    BROKEN_AFTER = 5

    def __init__(self, bot: Bot, channels: list[Channel]):
        self.bot = bot
        self.chat_ids = [ch.telegram_id for ch in channels]
        self._errors: dict[int, int] = {cid: 0 for cid in self.chat_ids}
        self._answered: set[int] = set()
        self.broken: set[int] = set()

    async def __call__(self, user_id: int) -> bool | None:
        active = [cid for cid in self.chat_ids if cid not in self.broken]
        if not active:
            return True
        results = await asyncio.gather(*[check_member(self.bot, cid, user_id) for cid in active])
        verdict: bool | None = True
        for cid, res in zip(active, results):
            if res is None:
                self._errors[cid] += 1
                if cid not in self._answered and self._errors[cid] >= self.BROKEN_AFTER:
                    self.broken.add(cid)
                    logging.error(f"Канал {cid} не отвечает на проверку подписки — пропускаем его")
                if verdict is not False:
                    verdict = None
            else:
                self._answered.add(cid)
                self._errors[cid] = 0
                if res is False:
                    verdict = False
        return verdict


class GiveawayService:

    # ── Права и валидация ────────────────────────────────────────────────────
    async def _validate_publish(self, db: AsyncSession, bot: Bot, user_id: int, data: dict) -> None:
        def bad(msg: str):
            raise HTTPException(status_code=400, detail=msg)

        title = (data.get("title") or "").strip()
        if not title:
            bad("Укажите название розыгрыша")
        if len(title) > MAX_TITLE_LEN:
            bad(f"Название слишком длинное (максимум {MAX_TITLE_LEN} символов)")
        data["title"] = title

        button_text = (data.get("button_text") or "").strip()
        if not button_text or len(button_text) > MAX_BUTTON_TEXT_LEN:
            bad(f"Текст кнопки должен быть от 1 до {MAX_BUTTON_TEXT_LEN} символов")
        data["button_text"] = button_text

        if not 1 <= int(data.get("winners_count") or 0) <= MAX_WINNERS:
            bad(f"Количество победителей — от 1 до {MAX_WINNERS}")
        if not 0 <= int(data.get("max_invites") or 0) <= MAX_INVITES:
            bad(f"Лимит приглашений — от 0 до {MAX_INVITES}")

        now = _now()
        end_date = _aware(data.get("end_date"))
        start_date = _aware(data.get("start_date"))
        if end_date is None:
            bad("Укажите дату окончания розыгрыша")
        if end_date <= now:
            bad("Дата окончания должна быть в будущем")
        if end_date - now > MAX_DURATION:
            bad("Розыгрыш не может длиться дольше года")
        if not data.get("start_immediately"):
            if start_date is None:
                bad("Укажите дату начала или выберите «Начать сразу»")
            if start_date >= end_date:
                bad("Дата окончания должна быть позже даты начала")
        data["end_date"], data["start_date"] = end_date, start_date

        template = await db.scalar(select(PostTemplate).where(
            PostTemplate.id == data.get("template_id"), PostTemplate.owner_id == user_id))
        if not template:
            bad("Шаблон поста не найден")

        if not data.get("publish_channels"):
            bad("Выберите хотя бы один канал для публикации")
        if data.get("use_boosts") and not data.get("boost_channels"):
            bad("Выберите хотя бы один канал для бустов или выключите бусты")
        if not data.get("use_boosts"):
            data["boost_channels"] = []   # бусты выключены — каналы для буста не нужны

        lists = ("sponsor_channels", "publish_channels", "result_channels", "boost_channels")
        all_ids: set[int] = set()
        for key in lists:
            ids = list(dict.fromkeys(data.get(key) or []))  # без дублей, порядок сохраняем
            if len(ids) > MAX_CHANNELS_PER_LIST:
                bad(f"Слишком много каналов (максимум {MAX_CHANNELS_PER_LIST} в одном списке)")
            data[key] = ids
            all_ids.update(ids)

        channels = {ch.id: ch for ch in await channel_repo.get_by_ids(db, list(all_ids))} if all_ids else {}
        for cid in all_ids:
            ch = channels.get(cid)
            if not ch or not ch.is_active:
                bad("Один из выбранных каналов не найден. Обновите список каналов.")
            # Канал можно использовать, если ты его добавил(а) или ты админ этого канала в Telegram
            if ch.owner_id != user_id and not await is_chat_admin(bot, ch.telegram_id, user_id):
                bad(f"Нет прав на канал «{ch.title}»: его может использовать только администратор канала")

    # ── Превью с кнопками «Принять / Отмена» ─────────────────────────────────
    async def send_confirmation_to_bot(self, bot: Bot, user_id: int, giveaway_id: int):
        # Своя сессия: к моменту запуска фоновой задачи сессия запроса может быть уже закрыта
        try:
            async with AsyncSessionLocal() as db:
                giveaway = await giveaway_repo.get_by_id(db, giveaway_id)
                if not giveaway:
                    return
                template = await db.scalar(select(PostTemplate).where(PostTemplate.id == giveaway.template_id))
                if not template:
                    return

                async def channel_lines(ids: list[int]) -> str:
                    if not ids:
                        return "—"
                    by_id = {ch.id: ch for ch in await channel_repo.get_by_ids(db, ids)}
                    ordered = [by_id[i] for i in ids if i in by_id]
                    return "\n".join(f"{n}. 📢 {esc(ch.title)}" for n, ch in enumerate(ordered, 1)) or "—"

                sponsor_lines = await channel_lines(giveaway.sponsor_channel_ids)
                publish_lines = await channel_lines(giveaway.publish_channel_ids)
                result_lines = await channel_lines(giveaway.result_channel_ids)

                # Время показываем в часовом поясе того, кто читает (а не в UTC)
                start_str = "Сразу" if giveaway.start_immediately else tg_time(giveaway.start_date)
                end_str = tg_time(giveaway.end_date)

                url = await giveaway_link(bot, giveaway.id)
                post_msg_id = await _send_post(bot, user_id, template, giveaway, url)

                details = (
                    f"👀 <b>Ваш пост</b> 👆\n\n"
                    f"📋 <b>Информация:</b>\n"
                    f"🏷 Название: {esc(giveaway.title)}\n"
                    f"⏰ Старт: {start_str} | 🏁 Финиш: {end_str}\n"
                    f"🏆 Призов: {giveaway.winners_count}\n"
                    f"📌 <b>Спонсоры:</b>\n{sponsor_lines}\n"
                    f"📢 <b>Публикация:</b>\n{publish_lines}\n"
                    f"📊 <b>Итоги:</b>\n{result_lines}"
                )
                params = {
                    "chat_id": user_id, "text": details, "parse_mode": "HTML",
                    "reply_markup": {"inline_keyboard": [[
                        {"text": "✅ Принять", "callback_data": f"confirm_gw_{giveaway.id}"},
                        {"text": "❌ Отмена", "callback_data": f"cancel_gw_{giveaway.id}"},
                    ]]},
                }
                if post_msg_id:
                    params["reply_to_message_id"] = post_msg_id
                data = await tg_call(bot, "sendMessage", params)
                if not data.get("ok"):
                    logging.error(f"Confirmation message failed for GW {giveaway_id}: {data}")
        except Exception as e:
            logging.error(f"send_confirmation_to_bot error for GW {giveaway_id}: {e}", exc_info=True)

    # ── Публикация в каналы ──────────────────────────────────────────────────
    async def _post_to_channels_task(self, giveaway_id: int):
        async with Bot(token=os.getenv("BOT_TOKEN"), default=DefaultBotProperties(parse_mode=ParseMode.HTML)) as bot:
            async with CelerySessionLocal() as db:
                giveaway = await db.scalar(select(Giveaway).where(Giveaway.id == giveaway_id))
                if not giveaway or giveaway.status != "active":
                    return
                template = await db.scalar(select(PostTemplate).where(PostTemplate.id == giveaway.template_id))
                if not template:
                    return

                by_id = {ch.id: ch for ch in await channel_repo.get_by_ids(db, giveaway.publish_channel_ids or [])}
                channels = [by_id[i] for i in (giveaway.publish_channel_ids or []) if i in by_id]
                url = await giveaway_link(bot, giveaway.id)
                count = await participant_repo.count_by_giveaway(db, giveaway_id)

                # Если задача запустилась повторно — не публикуем второй раз туда, где пост уже есть
                already = set((await db.scalars(
                    select(GiveawayPost.chat_id).where(GiveawayPost.giveaway_id == giveaway_id))).all())

                for ch in channels:
                    if ch.telegram_id in already:
                        continue
                    try:
                        # Вдруг отменили прямо во время публикации (между каналами)
                        await db.refresh(giveaway)
                        if giveaway.status != "active":
                            break

                        msg_id = await _send_post(bot, ch.telegram_id, template, giveaway, url, count)
                        if msg_id:
                            db.add(GiveawayPost(giveaway_id=giveaway_id, chat_id=ch.telegram_id, message_id=msg_id))
                            if not giveaway.post_message_id:
                                giveaway.post_message_id = msg_id
                                giveaway.post_channel_id = ch.telegram_id
                            await db.commit()
                        await asyncio.sleep(0.5)
                    except Exception as e:
                        await db.rollback()
                        logging.error(f"Publish error {ch.title}: {e}")

    # ── Кнопка под постами (все каналы) ──────────────────────────────────────
    async def _edit_all_buttons(self, db: AsyncSession, bot: Bot, giveaway: Giveaway,
                                reply_markup: dict | None = None, *, count: int | None = None) -> None:
        """count задан — ставим кнопку «Участвовать (N)»; иначе ставим reply_markup как есть
        (None = убрать кнопку)."""
        posts = (await db.scalars(
            select(GiveawayPost).where(GiveawayPost.giveaway_id == giveaway.id))).all()
        if not posts:
            return
        url = await giveaway_link(bot, giveaway.id) if count is not None else ""
        for post in posts:
            base = {"chat_id": post.chat_id, "message_id": post.message_id}
            if count is not None:
                data = await _call_with_button(bot, "editMessageReplyMarkup", base, giveaway, url, count)
            else:
                data = await tg_call(bot, "editMessageReplyMarkup",
                                     {**base, "reply_markup": reply_markup or {"inline_keyboard": []}})
            if not data.get("ok") and "not modified" not in str(data.get("description", "")).lower():
                logging.warning(f"Button edit failed for GW {giveaway.id} in {post.chat_id}: {data}")
            await asyncio.sleep(0.1)

    async def update_giveaway_button_count(self, db: AsyncSession, bot: Bot, giveaway_id: int):
        giveaway = await giveaway_repo.get_by_id(db, giveaway_id)
        if not giveaway or giveaway.status != "active":
            return
        p_count = await participant_repo.count_by_giveaway(db, giveaway_id)

        # Не дёргаем Telegram, если число на кнопке не изменилось
        r, key = None, f"btn:count:{giveaway_id}"
        try:
            r = _redis()
            if await r.get(key) == str(p_count):
                return
        except Exception:
            r = None
        try:
            await self._edit_all_buttons(db, bot, giveaway, count=p_count)
            if r is not None:
                await r.set(key, str(p_count), ex=24 * 3600)
                # «Окно тишины»: следующая правка не раньше чем через 5 секунд
                await r.set(f"btn:lead:{giveaway_id}", "1", ex=5)
        except Exception as e:
            logging.error(f"Button update error for GW {giveaway_id}: {e}")
        finally:
            if r is not None:
                try:
                    await r.aclose()
                except Exception:
                    pass

    async def _show_finished_button(self, db: AsyncSession, bot: Bot, giveaway: Giveaway) -> None:
        """После итогов: серая неактивная кнопка «Розыгрыш завершён» (Bot API 10.3).
        Если клиент/сервер её не принял — просто убираем кнопку, как раньше."""
        posts = (await db.scalars(
            select(GiveawayPost).where(GiveawayPost.giveaway_id == giveaway.id))).all()
        for post in posts:
            base = {"chat_id": post.chat_id, "message_id": post.message_id}
            data = await tg_call(bot, "editMessageReplyMarkup", {
                **base,
                "reply_markup": {"inline_keyboard": [[{"text": FINISHED_BUTTON_TEXT, "disabled": {}}]]},
            })
            if not data.get("ok"):
                await tg_call(bot, "editMessageReplyMarkup", {**base, "reply_markup": {"inline_keyboard": []}})
            await asyncio.sleep(0.1)

    # ── Подведение итогов ────────────────────────────────────────────────────
    async def _finalize_giveaway_task(self, giveaway_id: int):
        # Замок: два воркера не должны подводить итоги одного розыгрыша одновременно.
        # Если Redis недоступен — работаем без замка (статус "completed" всё равно защищает от повтора).
        r, lock_key, locked = None, f"lock:finalize:{giveaway_id}", False
        try:
            r = _redis()
            locked = bool(await r.set(lock_key, "1", nx=True, ex=FINALIZE_LOCK_TTL))
            if not locked:
                logging.info(f"Finalize for GW {giveaway_id} is already running — skip")
                await r.aclose()
                return
        except Exception as e:
            logging.warning(f"Finalize lock unavailable for GW {giveaway_id}: {e}")
        try:
            await self._finalize_locked(giveaway_id)
        finally:
            if r is not None:
                try:
                    if locked:
                        await r.delete(lock_key)
                    await r.aclose()
                except Exception:
                    pass

    async def _finalize_locked(self, giveaway_id: int):
        async with Bot(token=os.getenv("BOT_TOKEN"),
                       default=DefaultBotProperties(parse_mode=ParseMode.HTML)) as bot:
            async with CelerySessionLocal() as db:
                giveaway = await giveaway_repo.get_by_id(db, giveaway_id)
                if not giveaway or giveaway.status in ("completed", "cancelled"):
                    return

                giveaway.status = "finalizing"
                giveaway.finalize_started_at = _now()
                await db.commit()

                participants = await participant_repo.get_all_by_giveaway(db, giveaway_id)
                sponsor_channels = await channel_repo.get_by_ids(db, giveaway.sponsor_channel_ids or []) \
                    if giveaway.sponsor_channel_ids else []

                p_map: dict[int, Participant] = {}
                weights: dict[int, int] = {}
                pre_winners: list[int] = []
                for p in participants:
                    p_map[p.user_id] = p
                    if p.is_winner:
                        pre_winners.append(p.user_id)
                    elif p.is_active:
                        weights[p.user_id] = participant_weight(
                            p.invite_count, getattr(p, "boost_count", 0),
                            use_boosts=giveaway.use_boosts, use_invites=giveaway.use_invites,
                            max_invites=giveaway.max_invites)

                need = giveaway.winners_count - len(pre_winners)

                # Случайный порядок с учётом весов (бусты и приглашения дают больше шансов),
                # затем идём по нему и берём первых, кто реально подписан на спонсоров.
                order = weighted_order(weights)
                checker = SubscriptionChecker(bot, sponsor_channels) if sponsor_channels else None
                drawn, rejected = await pick_winners(order, need, checker)

                for uid in rejected:
                    p_map[uid].is_active = False

                winners = set(pre_winners) | set(drawn)
                for p in participants:
                    p.is_winner = p.user_id in winners

                giveaway.status = "completed"
                await db.commit()

                await self._publish_results(db, bot, giveaway)
                await self._show_finished_button(db, bot, giveaway)

    async def _publish_results(self, db: AsyncSession, bot: Bot, giveaway: Giveaway) -> None:
        if not giveaway.result_channel_ids:
            return
        wd = await participant_repo.get_winners_with_users(db, giveaway.id)

        winners_lines = []
        for i, (p, u) in enumerate(wd, 1):
            if u.username:
                name_link = f'<a href="https://t.me/{esc(u.username)}">@{esc(u.username)}</a>'
            else:
                name_link = f'<a href="tg://user?id={u.telegram_id}">{esc(u.first_name) or "Участник"}</a>'
            winners_lines.append(f"{i}. {name_link}")
        winners_text = "\n".join(winners_lines) if winners_lines else "Победителей нет — никто не выполнил условия."

        check_url = f"https://t.me/{await get_bot_username(bot)}?start=checklot{giveaway.id}"
        text = (
            f'🎉 Результаты розыгрыша "<b>{esc(giveaway.title)}</b>":\n\n'
            f'🏆 Победители:\n{winners_text}\n\n'
            f'<a href="{check_url}">✔️ Проверить результаты</a>'
        )

        posts = {p.chat_id: p.message_id for p in (await db.scalars(
            select(GiveawayPost).where(GiveawayPost.giveaway_id == giveaway.id))).all()}

        for ch in await channel_repo.get_by_ids(db, giveaway.result_channel_ids):
            params: dict = {
                "chat_id": ch.telegram_id, "text": text, "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            }
            # Отвечаем на пост розыгрыша, если он был опубликован в этом же канале
            if ch.telegram_id in posts:
                params["reply_parameters"] = {
                    "message_id": posts[ch.telegram_id], "allow_sending_without_reply": True}
            data = await tg_call(bot, "sendMessage", params)
            if not data.get("ok"):
                logging.error(f"Failed to post results to {ch.telegram_id}: {data}")
            await asyncio.sleep(0.3)

    # ── Создание / подтверждение ─────────────────────────────────────────────
    async def publish_giveaway(self, db: AsyncSession, bot: Bot,
                               user_id: int, data: dict, bg_tasks) -> int:
        await self._validate_publish(db, bot, user_id, data)

        giveaway = await giveaway_repo.create(db, obj_in_data={
            "creator_id":          user_id,
            "title":               data["title"],
            "template_id":         data["template_id"],
            "button_text":         data["button_text"],
            "button_color_emoji":  (data.get("button_emoji") or "")[:10],
            "button_color":        data.get("button_color") if data.get("button_color") in BUTTON_STYLE_MAP else "default",
            "button_custom_emoji_id": data.get("button_custom_emoji_id"),
            "mascot_id":           data.get("mascot_id", "1-duck"),
            "sponsor_channel_ids": data["sponsor_channels"],
            "publish_channel_ids": data["publish_channels"],
            "result_channel_ids":  data["result_channels"],
            "boost_channel_ids":   data["boost_channels"],
            "start_immediately":   data["start_immediately"],
            "start_date":          data.get("start_date"),
            "end_date":            data.get("end_date"),
            "winners_count":       data["winners_count"],
            "use_boosts":          data["use_boosts"],
            "use_invites":         data["use_invites"],
            "max_invites":         data["max_invites"],
            "use_captcha":         data["use_captcha"],
            "status":              "pending_confirmation",
        })
        bg_tasks.add_task(self.send_confirmation_to_bot, bot, user_id, giveaway.id)
        return giveaway.id

    async def confirm_giveaway(self, giveaway_id: int, user_id: int) -> str:
        """Подтвердить может только создатель и только розыгрыш, который ждёт подтверждения."""
        async with AsyncSessionLocal() as db:
            giveaway = await giveaway_repo.get_by_id(db, giveaway_id)
            if not giveaway or giveaway.creator_id != user_id:
                raise ValueError("Розыгрыш не найден")
            if giveaway.status == "pending_confirmation" and _aware(giveaway.end_date) \
                    and _aware(giveaway.end_date) <= _now():
                raise ValueError("Дата окончания уже прошла. Перенесите итоги на странице розыгрыша "
                                 "в приложении и подтвердите снова.")
            new_status = "active" if giveaway.start_immediately else "pending"
            # Атомарно: повторное нажатие (или подделанный запрос) ничего не запустит второй раз
            res = await db.execute(
                update(Giveaway)
                .where(Giveaway.id == giveaway_id, Giveaway.creator_id == user_id,
                       Giveaway.status == "pending_confirmation")
                .values(status=new_status)
                .returning(Giveaway.id)
            )
            if not res.scalar_one_or_none():
                await db.rollback()
                raise ValueError("Этот розыгрыш уже подтверждён или отменён")
            await db.commit()
            if new_status == "active":
                celery.send_task("tasks.giveaway_tasks.task_publish_giveaway", args=[giveaway_id])
            return giveaway.title

    async def cancel_giveaway_confirmation(self, giveaway_id: int, user_id: int) -> str:
        async with AsyncSessionLocal() as db:
            giveaway = await giveaway_repo.get_by_id(db, giveaway_id)
            if not giveaway or giveaway.creator_id != user_id:
                raise ValueError("Розыгрыш не найден")
            res = await db.execute(
                update(Giveaway)
                .where(Giveaway.id == giveaway_id, Giveaway.creator_id == user_id,
                       Giveaway.status == "pending_confirmation")
                .values(status="cancelled")
                .returning(Giveaway.id)
            )
            if not res.scalar_one_or_none():
                await db.rollback()
                raise ValueError("Этот розыгрыш уже подтверждён или отменён")
            await db.commit()
            return giveaway.title

    async def finalize_giveaway(self, db: AsyncSession, bot: Bot,
                                giveaway_id: int, user_id: int, bg_tasks):
        giveaway = await giveaway_repo.get_active_by_id(db, giveaway_id)
        if not giveaway or giveaway.creator_id != user_id:
            raise HTTPException(status_code=403, detail="Нет прав или розыгрыш не найден")

        # Атомарный перевод статуса (исключает двойное подведение итогов)
        result = await db.execute(
            update(Giveaway)
            .where(Giveaway.id == giveaway_id, Giveaway.status == "active")
            .values(status="finalizing", finalize_started_at=_now())
            .returning(Giveaway.id)
        )
        if not result.scalar_one_or_none():
            return {"status": "processing"}

        await db.commit()
        celery.send_task("tasks.giveaway_tasks.task_finalize_giveaway", args=[giveaway_id])
        return {"status": "processing"}

    # ── Чтение ───────────────────────────────────────────────────────────────
    async def get_creator_giveaways(self, db: AsyncSession, user_id: int) -> list[dict]:
        giveaways = await giveaway_repo.get_all_by_creator(db, user_id)
        counts: dict[int, int] = {}
        if giveaways:
            # Один запрос на все розыгрыши вместо отдельного запроса на каждый
            rows = await db.execute(
                select(Participant.giveaway_id, func.count(Participant.id))
                .where(Participant.giveaway_id.in_([g.id for g in giveaways]))
                .group_by(Participant.giveaway_id)
            )
            counts = {gid: cnt for gid, cnt in rows.all()}
        return [{
            "id":                 g.id,
            "title":              g.title,
            "status":             g.status,
            "participants_count": counts.get(g.id, 0),
            "winners_count":      g.winners_count,
            "start_date":         g.start_date.isoformat() if g.start_date else None,
            "end_date":           g.end_date.isoformat() if g.end_date else None,
        } for g in giveaways]

    async def get_giveaway_status(self, db: AsyncSession, giveaway_id: int, user_id: int) -> dict:
        g = await giveaway_repo.get_by_id(db, giveaway_id)
        # Этот эндпоинт — для страницы управления, поэтому только создателю
        if not g or g.creator_id != user_id:
            raise HTTPException(status_code=404, detail="Розыгрыш не найден")
        winners = []
        if g.status == "completed":
            wd = await participant_repo.get_winners_with_users(db, giveaway_id)
            winners = [{"name": u.first_name, "username": u.username} for _, u in wd]
        return {
            "status": g.status,
            "winners": winners,
            "title": g.title,
            "start_immediately": g.start_immediately,
            "start_date": g.start_date.isoformat() if g.start_date else None,
            "end_date": g.end_date.isoformat() if g.end_date else None,
        }

    async def change_end_date(self, db: AsyncSession, giveaway_id: int, user_id: int,
                              new_end: datetime) -> dict:
        """Перенос подведения итогов. Только создатель и только пока розыгрыш не завершён."""
        g = await giveaway_repo.get_by_id(db, giveaway_id)
        if not g or g.creator_id != user_id:
            raise HTTPException(status_code=404, detail="Розыгрыш не найден")
        if g.status not in ("pending_confirmation", "pending", "active"):
            raise HTTPException(status_code=400, detail="Итоги этого розыгрыша уже подводятся или подведены")

        new_end = _aware(new_end)
        now = _now()
        if new_end <= now:
            raise HTTPException(status_code=400, detail="Новая дата итогов должна быть в будущем")
        if new_end - now > MAX_DURATION:
            raise HTTPException(status_code=400, detail="Розыгрыш не может длиться дольше года")
        start = _aware(g.start_date)
        if not g.start_immediately and start and new_end <= start:
            raise HTTPException(status_code=400, detail="Дата итогов должна быть позже даты начала")

        # Атомарно: если итоги начали подводиться прямо сейчас — дату уже не меняем
        res = await db.execute(
            update(Giveaway)
            .where(Giveaway.id == giveaway_id, Giveaway.creator_id == user_id,
                   Giveaway.status.in_(("pending_confirmation", "pending", "active")))
            .values(end_date=new_end)
            .returning(Giveaway.id)
        )
        if not res.scalar_one_or_none():
            await db.rollback()
            raise HTTPException(status_code=400, detail="Итоги этого розыгрыша уже подводятся")
        await db.commit()
        return {"status": "success", "end_date": new_end.isoformat()}

    # ── Дополнительные победители ────────────────────────────────────────────
    async def draw_additional_winners(self, db: AsyncSession, bot: Bot,
                                      giveaway_id: int, count: int, user_id: int):
        g = await giveaway_repo.get_by_id(db, giveaway_id)
        if not g or g.creator_id != user_id:
            raise HTTPException(status_code=403, detail="Розыгрыш не найден или нет прав")
        if g.status != "completed":
            raise HTTPException(status_code=400, detail="Розыгрыш ещё не завершён")

        parts = await participant_repo.get_all_by_giveaway(db, giveaway_id)
        avail = {p.user_id: p for p in parts if p.is_active and not p.is_winner}
        weights = {
            uid: participant_weight(p.invite_count, getattr(p, "boost_count", 0),
                                    use_boosts=g.use_boosts, use_invites=g.use_invites,
                                    max_invites=g.max_invites)
            for uid, p in avail.items()
        }

        sponsor_channels = await channel_repo.get_by_ids(db, g.sponsor_channel_ids or []) \
            if g.sponsor_channel_ids else []
        checker = SubscriptionChecker(bot, sponsor_channels) if sponsor_channels else None
        new_winners, rejected = await pick_winners(weighted_order(weights), count, checker)

        for uid in rejected:
            avail[uid].is_active = False
        for uid in new_winners:
            avail[uid].is_winner = True
        g.winners_count += len(new_winners)
        await db.commit()

        if new_winners and g.result_channel_ids:
            users = {u.telegram_id: u for u in (await db.execute(
                select(User).where(User.telegram_id.in_(new_winners)))).scalars().all()}
            lines = []
            for uid in new_winners:
                u = users.get(uid)
                if u and u.username:
                    lines.append(f'🏆 <a href="https://t.me/{esc(u.username)}">@{esc(u.username)}</a>')
                else:
                    name = esc(u.first_name) if u and u.first_name else "Участник"
                    lines.append(f'🏆 <a href="tg://user?id={uid}">{name}</a>')
            post = (f"🎉 <b>Дополнительные победители!</b>\n"
                    f"Розыгрыш «{esc(g.title)}»:\n\n" + "\n".join(lines))
            for ch in await channel_repo.get_by_ids(db, g.result_channel_ids):
                data = await tg_call(bot, "sendMessage", {
                    "chat_id": ch.telegram_id, "text": post, "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True}})
                if not data.get("ok"):
                    logging.error(f"Additional winners post failed for {ch.telegram_id}: {data}")

        return {"status": "success", "drawn_count": len(new_winners)}

    # ── Отмена ───────────────────────────────────────────────────────────────
    async def cancel_giveaway(self, db: AsyncSession, bot: Bot, giveaway_id: int, user_id: int):
        giveaway = await giveaway_repo.get_by_id(db, giveaway_id)
        if not giveaway or giveaway.creator_id != user_id:
            raise HTTPException(status_code=403, detail="Нет прав или розыгрыш не найден")

        if giveaway.status in ["completed", "cancelled", "finalizing"]:
            raise HTTPException(status_code=400, detail="Нельзя отменить этот розыгрыш")

        giveaway.status = "cancelled"
        await db.commit()

        # Убираем кнопку из постов во ВСЕХ каналах (чтобы люди не кликали)
        try:
            await self._edit_all_buttons(db, bot, giveaway, reply_markup=None)
        except Exception as e:
            logging.warning(f"Не удалось убрать кнопки у отменённого розыгрыша {giveaway_id}: {e}")

        return {"status": "success"}


giveaway_service = GiveawayService()
