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

from database import AsyncSessionLocal, DATABASE_URL
from models import Giveaway, GiveawayPost, PostTemplate, Channel, Participant, User
from repositories.giveaway_repo import giveaway_repo
from repositories.participant_repo import participant_repo
from repositories.channel_repo import channel_repo
from services.max_api import MaxBot, MaxApiError, keyboard, callback_button, link_button, app_button
from services.post_sender import send_template, template_attachments
from services.draw import participant_weight, weighted_order, pick_winners, assign_places
from services.max_utils import fmt_time, esc, bot_link, is_chat_admin, check_member, user_display
from celery_app import celery

celery_engine = create_async_engine(DATABASE_URL, poolclass=NullPool, echo=False)
CelerySessionLocal = async_sessionmaker(bind=celery_engine, expire_on_commit=False)

# ── Ограничения формы создания ───────────────────────────────────────────────
MAX_TITLE_LEN = 100
MAX_BUTTON_TEXT_LEN = 50
MAX_WINNERS = 100
MAX_INVITES = 1000
MAX_CHANNELS_PER_LIST = 20
MAX_DURATION = timedelta(days=366)

FINISHED_BUTTON_TEXT = "🏁 Итоги розыгрыша"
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

def _button_text(giveaway: Giveaway, count: int = 0) -> str:
    emoji = (giveaway.button_color_emoji or "").strip()
    base = f"{emoji} {giveaway.button_text}" if emoji else giveaway.button_text
    return f"{base} ({count})" if count > 0 else base


async def join_keyboard(bot: MaxBot, giveaway: Giveaway, count: int = 0) -> dict:
    """Кнопка «Участвовать (N)» под постом: открывает мини-приложение сразу на розыгрыше."""
    return keyboard([[await app_button(bot, _button_text(giveaway, count), f"gw_{giveaway.id}")]])


async def _send_post(bot: MaxBot, template: PostTemplate, giveaway: Giveaway, *,
                     chat_id: int | None = None, user_id: int | None = None, count: int = 0) -> str | None:
    """Отправляет пост розыгрыша. Возвращает mid сообщения."""
    try:
        msg = await send_template(bot, template, chat_id=chat_id, user_id=user_id,
                                  keyboard=await join_keyboard(bot, giveaway, count))
        return (msg.get("body") or {}).get("mid")
    except MaxApiError as e:
        logging.error(f"MAX API error (post to {chat_id or user_id}): {e}")
        return None


class SubscriptionChecker:
    """Проверка подписки на все каналы-спонсоры для одного кандидата.

    Если канал вообще перестал отвечать (например, бота убрали из админов), после
    нескольких ошибок подряд без единого успешного ответа мы перестаём его проверять —
    иначе розыгрыш остался бы совсем без победителей.
    """
    BROKEN_AFTER = 5

    def __init__(self, bot: MaxBot, channels: list[Channel]):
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
    async def _validate_publish(self, db: AsyncSession, bot: MaxBot, user_id: int, data: dict) -> None:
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
        # В MAX нет бустов каналов — эта механика всегда выключена
        data["use_boosts"] = False
        data["boost_channels"] = []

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
            # Канал можно использовать, если ты его добавил(а) или ты админ этого канала в MAX
            if ch.owner_id != user_id and not await is_chat_admin(bot, ch.telegram_id, user_id):
                bad(f"Нет прав на канал «{ch.title}»: его может использовать только администратор канала")

    # ── Превью с кнопками «Принять / Отмена» ─────────────────────────────────
    async def send_confirmation_to_bot(self, bot: MaxBot, user_id: int, giveaway_id: int):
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

                start_str = "Сразу" if giveaway.start_immediately else fmt_time(giveaway.start_date)
                end_str = fmt_time(giveaway.end_date)

                post_mid = await _send_post(bot, template, giveaway, user_id=user_id)

                details = (
                    f"👀 <b>Ваш пост</b> 👆\n\n"
                    f"📋 <b>Информация:</b>\n"
                    f"🏷 Название: {esc(giveaway.title)}\n"
                    f"⏰ Старт: {start_str}\n🏁 Итоги: {end_str}\n"
                    f"🏆 Призов: {giveaway.winners_count}\n"
                    f"📌 <b>Спонсоры:</b>\n{sponsor_lines}\n"
                    f"📢 <b>Публикация:</b>\n{publish_lines}\n"
                    f"📊 <b>Итоги:</b>\n{result_lines}"
                )
                await bot.send_message(
                    user_id=user_id, text=details, reply_to=post_mid,
                    attachments=[keyboard([[
                        callback_button("✅ Принять", f"confirm_gw_{giveaway.id}"),
                        callback_button("❌ Отмена", f"cancel_gw_{giveaway.id}"),
                    ]])])
        except Exception as e:
            logging.error(f"send_confirmation_to_bot error for GW {giveaway_id}: {e}", exc_info=True)

    # ── Публикация в каналы ──────────────────────────────────────────────────
    async def _post_to_channels_task(self, giveaway_id: int):
        bot = MaxBot()
        async with CelerySessionLocal() as db:
            giveaway = await db.scalar(select(Giveaway).where(Giveaway.id == giveaway_id))
            if not giveaway or giveaway.status != "active":
                return
            template = await db.scalar(select(PostTemplate).where(PostTemplate.id == giveaway.template_id))
            if not template:
                return

            by_id = {ch.id: ch for ch in await channel_repo.get_by_ids(db, giveaway.publish_channel_ids or [])}
            channels = [by_id[i] for i in (giveaway.publish_channel_ids or []) if i in by_id]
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

                    mid = await _send_post(bot, template, giveaway, chat_id=ch.telegram_id, count=count)
                    if mid:
                        db.add(GiveawayPost(giveaway_id=giveaway_id, chat_id=ch.telegram_id, message_id=mid))
                        if not giveaway.post_message_id:
                            giveaway.post_message_id = mid
                            giveaway.post_channel_id = ch.telegram_id
                        await db.commit()
                    await asyncio.sleep(0.5)
                except Exception as e:
                    await db.rollback()
                    logging.error(f"Publish error {ch.title}: {e}")

    # ── Кнопка под постами (все каналы) ──────────────────────────────────────
    async def _edit_all_posts(self, db: AsyncSession, bot: MaxBot, giveaway: Giveaway,
                              kb: dict | None) -> None:
        """Ставит под постами во всех каналах клавиатуру kb (None — без кнопок).
        В MAX правка заменяет все вложения, поэтому пост собирается заново из шаблона."""
        posts = (await db.scalars(
            select(GiveawayPost).where(GiveawayPost.giveaway_id == giveaway.id))).all()
        if not posts:
            return
        template = await db.scalar(select(PostTemplate).where(PostTemplate.id == giveaway.template_id)) \
            if giveaway.template_id else None
        if not template:
            logging.warning(f"GW {giveaway.id}: шаблон поста удалён — кнопки не обновить")
            return
        for post in posts:
            try:
                await bot.edit_message(post.message_id, text=template.text or None,
                                       attachments=template_attachments(template, kb))
            except MaxApiError as e:
                logging.warning(f"Post edit failed for GW {giveaway.id} in {post.chat_id}: {e}")
            await asyncio.sleep(0.15)

    async def update_giveaway_button_count(self, db: AsyncSession, bot: MaxBot, giveaway_id: int):
        giveaway = await giveaway_repo.get_by_id(db, giveaway_id)
        if not giveaway or giveaway.status != "active":
            return
        p_count = await participant_repo.count_by_giveaway(db, giveaway_id)

        # Не дёргаем MAX, если число на кнопке не изменилось
        r, key = None, f"btn:count:{giveaway_id}"
        try:
            r = _redis()
            if await r.get(key) == str(p_count):
                return
        except Exception:
            r = None
        try:
            await self._edit_all_posts(db, bot, giveaway, await join_keyboard(bot, giveaway, p_count))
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

    async def _show_finished_button(self, db: AsyncSession, bot: MaxBot, giveaway: Giveaway) -> None:
        """После итогов вместо «Участвовать» — кнопка «Итоги розыгрыша» (открывает бота с результатами)."""
        url = await bot_link(bot, f"checklot{giveaway.id}")
        await self._edit_all_posts(db, bot, giveaway, keyboard([[link_button(FINISHED_BUTTON_TEXT, url)]]))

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
        async with MaxBot() as bot:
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
                # Назначенные вручную победители: {user_id: место}. Их не проверяем и не
                # кладём в жребий — выбор админа рандом не перезапишет.
                manual: dict[int, int | None] = {}
                for p in participants:
                    p_map[p.user_id] = p
                    if p.is_winner or p.winner_place is not None:
                        manual[p.user_id] = p.winner_place
                    elif p.is_active:
                        weights[p.user_id] = participant_weight(
                            p.invite_count, getattr(p, "boost_count", 0),
                            use_boosts=giveaway.use_boosts, use_invites=giveaway.use_invites,
                            max_invites=giveaway.max_invites)

                need = max(0, giveaway.winners_count - len(manual))

                # Случайный порядок с учётом весов (бусты и приглашения дают больше шансов),
                # затем идём по нему и берём первых, кто реально подписан на спонсоров.
                order = weighted_order(weights)
                checker = SubscriptionChecker(bot, sponsor_channels) if sponsor_channels else None
                drawn, rejected = await pick_winners(order, need, checker)

                for uid in rejected:
                    p_map[uid].is_active = False

                # Свободные места (не занятые вручную) получают победители жребия по порядку
                places = assign_places(giveaway.winners_count, manual, drawn)
                for p in participants:          # сначала освобождаем все места (уникальность)
                    p.is_winner, p.winner_place = False, None
                await db.flush()
                for p in participants:
                    if p.user_id in places:
                        p.is_winner, p.winner_place = True, places[p.user_id]

                giveaway.status = "completed"
                await db.commit()

                await self._publish_results(db, bot, giveaway)
                await self._show_finished_button(db, bot, giveaway)

    async def _publish_results(self, db: AsyncSession, bot: MaxBot, giveaway: Giveaway) -> None:
        if not giveaway.result_channel_ids:
            return
        wd = await participant_repo.get_winners_with_users(db, giveaway.id)
        winners_lines = [f"{i}. {user_display(u)}" for i, (_, u) in enumerate(wd, 1)]
        winners_text = "\n".join(winners_lines) if winners_lines else "Победителей нет — никто не выполнил условия."

        check_url = await bot_link(bot, f"checklot{giveaway.id}")
        text = (
            f'🎉 Результаты розыгрыша «<b>{esc(giveaway.title)}</b>»:\n\n'
            f'🏆 Победители:\n{winners_text}\n\n'
            f'<a href="{check_url}">✔️ Проверить результаты</a>'
        )

        posts = {p.chat_id: p.message_id for p in (await db.scalars(
            select(GiveawayPost).where(GiveawayPost.giveaway_id == giveaway.id))).all()}

        for ch in await channel_repo.get_by_ids(db, giveaway.result_channel_ids):
            reply_to = posts.get(ch.telegram_id)   # отвечаем на пост розыгрыша, если он в этом канале
            try:
                await bot.send_message(chat_id=ch.telegram_id, text=text, reply_to=reply_to,
                                       disable_link_preview=True)
            except MaxApiError as e:
                if reply_to:
                    try:
                        await bot.send_message(chat_id=ch.telegram_id, text=text, disable_link_preview=True)
                    except MaxApiError as e2:
                        logging.error(f"Failed to post results to {ch.telegram_id}: {e2}")
                else:
                    logging.error(f"Failed to post results to {ch.telegram_id}: {e}")
            await asyncio.sleep(0.3)

    # ── Создание / подтверждение ─────────────────────────────────────────────
    async def publish_giveaway(self, db: AsyncSession, bot: MaxBot,
                               user_id: int, data: dict, bg_tasks) -> int:
        await self._validate_publish(db, bot, user_id, data)

        giveaway = await giveaway_repo.create(db, obj_in_data={
            "creator_id":          user_id,
            "title":               data["title"],
            "template_id":         data["template_id"],
            "button_text":         data["button_text"],
            "button_color_emoji":  (data.get("button_emoji") or "")[:10],
            "button_color":        "default",         # в MAX нет цветных кнопок
            "button_custom_emoji_id": None,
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
            "use_captcha":         False,             # в MAX-версии капчи нет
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

    async def finalize_giveaway(self, db: AsyncSession, bot: MaxBot,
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
    async def draw_additional_winners(self, db: AsyncSession, bot: MaxBot,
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
        # Новым победителям — места после уже занятых, чтобы список итогов не сбился
        next_place = max((p.winner_place or 0) for p in parts if p.is_winner) if any(p.is_winner for p in parts) else 0
        for i, uid in enumerate(new_winners, 1):
            avail[uid].is_winner = True
            avail[uid].winner_place = next_place + i
        g.winners_count += len(new_winners)
        await db.commit()

        if new_winners and g.result_channel_ids:
            users = {u.telegram_id: u for u in (await db.execute(
                select(User).where(User.telegram_id.in_(new_winners)))).scalars().all()}
            lines = [f"🏆 {user_display(users[uid])}" if uid in users else "🏆 Участник"
                     for uid in new_winners]
            post = (f"🎉 <b>Дополнительные победители!</b>\n"
                    f"Розыгрыш «{esc(g.title)}»:\n\n" + "\n".join(lines))
            for ch in await channel_repo.get_by_ids(db, g.result_channel_ids):
                try:
                    await bot.send_message(chat_id=ch.telegram_id, text=post, disable_link_preview=True)
                except MaxApiError as e:
                    logging.error(f"Additional winners post failed for {ch.telegram_id}: {e}")

        return {"status": "success", "drawn_count": len(new_winners)}

    # ── Отмена ───────────────────────────────────────────────────────────────
    async def cancel_giveaway(self, db: AsyncSession, bot: MaxBot, giveaway_id: int, user_id: int):
        giveaway = await giveaway_repo.get_by_id(db, giveaway_id)
        if not giveaway or giveaway.creator_id != user_id:
            raise HTTPException(status_code=403, detail="Нет прав или розыгрыш не найден")

        if giveaway.status in ["completed", "cancelled", "finalizing"]:
            raise HTTPException(status_code=400, detail="Нельзя отменить этот розыгрыш")

        giveaway.status = "cancelled"
        await db.commit()

        # Убираем кнопку из постов во ВСЕХ каналах (чтобы люди не кликали)
        try:
            await self._edit_all_posts(db, bot, giveaway, None)
        except Exception as e:
            logging.warning(f"Не удалось убрать кнопки у отменённого розыгрыша {giveaway_id}: {e}")

        return {"status": "success"}


giveaway_service = GiveawayService()
