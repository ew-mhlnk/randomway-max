"""backend/services/participant_service.py"""
import os
import asyncio
import aiohttp
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from services.max_api import MaxBot
from services.max_utils import check_member
from fastapi import HTTPException

from api.dependencies import get_redis
from repositories.giveaway_repo import giveaway_repo
from repositories.participant_repo import participant_repo
from repositories.channel_repo import channel_repo

# Глобальный семафор — не более 15 одновременных запросов к MAX
_JOIN_TG_SEMAPHORE = asyncio.Semaphore(15)


class ParticipantService:
    
    @staticmethod
    def _channel_link(channel) -> str | None:
        """Ссылка на канал для участника (публичная ссылка MAX, сохранённая при подключении)."""
        return channel.invite_link or None

    async def _schedule_button_update(self, giveaway_id: int) -> None:
        """Счётчик на кнопке: обновляем сразу, но не чаще раза в ~5 секунд на розыгрыш.
        Если кто-то вступил во время «окна» — планируем одно догоняющее обновление."""
        from celery_app import celery
        task = "tasks.giveaway_tasks.task_update_button_count"
        try:
            r = await get_redis()
            if await r.set(f"btn:lead:{giveaway_id}", "1", nx=True, ex=5):
                celery.send_task(task, args=[giveaway_id])
            elif await r.set(f"btn:trail:{giveaway_id}", "1", nx=True, ex=5):
                celery.send_task(task, args=[giveaway_id], countdown=5)
        except Exception as e:
            logging.warning(f"Button debounce failed, updating directly: {e}")
            try:
                celery.send_task(task, args=[giveaway_id])
            except Exception as e2:
                logging.error(f"Не удалось поставить задачу обновления кнопки: {e2}")

    async def join_giveaway(
        self,
        db: AsyncSession,
        bot: MaxBot,
        giveaway_id: int,
        user_id: int,
        ref_code: str | None = None,
        payload: dict | None = None,
    ) -> dict:
        if payload is None: payload = {}

        giveaway = await giveaway_repo.get_active_by_id(db, giveaway_id)
        if not giveaway:
            raise HTTPException(status_code=400, detail="Розыгрыш не активен или не найден")

        existing = await participant_repo.get_by_user_and_giveaway(db, user_id, giveaway_id)
        if existing:
            boost_url = await self._get_boost_url(db, giveaway, user_id)
            return {
                "status": "already_joined",
                "giveaway": {
                    "title": giveaway.title, "use_boosts": giveaway.use_boosts,
                    "use_invites": giveaway.use_invites, "boost_url": boost_url, "max_invites": giveaway.max_invites,
                },
                "participant": {
                    "referral_code": existing.referral_code, "invite_count": existing.invite_count,
                    "has_boosted": existing.has_boosted, "boost_count": getattr(existing, "boost_count", 0),
                },
            }

        # --- Проверка Капчи ---
        if giveaway.use_captcha:
            captcha_token = payload.get("captcha_token")
            if not captcha_token:
                raise HTTPException(status_code=400, detail="Пройдите проверку на робота (Капча)")
            secret_key = os.getenv("TURNSTILE_SECRET_KEY")
            if secret_key:
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                        data={"secret": secret_key, "response": captcha_token},
                    ) as resp:
                        outcome = await resp.json()
                        if not outcome.get("success"):
                            raise HTTPException(status_code=400, detail="Капча не пройдена. Попробуйте ещё раз.")

        # ── Проверка подписок ───────────────────────────────────────────
        missing_channels =[]
        if giveaway.sponsor_channel_ids:
            channels = await channel_repo.get_by_ids(db, giveaway.sponsor_channel_ids)
            
            r = await get_redis()

            for ch in channels:
                cache_key = f"member:{ch.telegram_id}:{user_id}"
                if await r.get(cache_key) == "1":
                    continue
                # Спрашиваем MAX в реальном времени
                async with _JOIN_TG_SEMAPHORE:
                    is_member = await check_member(bot, ch.telegram_id, user_id)
                if is_member:
                    # Запоминаем только УСПЕШНУЮ подписку, чтобы повторная проверка после
                    # подписки срабатывала сразу
                    await r.set(cache_key, "1", ex=60)
                    continue
                # Не подписан или MAX не ответил (например, бота убрали из админов)
                missing_channels.append({"id": ch.id, "title": ch.title, "url": self._channel_link(ch)})

        if missing_channels:
            return {"status": "missing_subscriptions", "channels": missing_channels}

        # --- Сохраняем участника ---
        # Реферальный код засчитываем, только если он реально из ЭТОГО розыгрыша
        if ref_code:
            ref_code = ref_code.strip()[:20]
            inviter = await participant_repo.get_by_ref_code(db, ref_code, giveaway_id)
            if not inviter or inviter.user_id == user_id:
                ref_code = None

        from sqlalchemy.exc import IntegrityError
        try:
            participant = await participant_repo.create(db, obj_in_data={
                "giveaway_id": giveaway_id,
                "user_id":     user_id,
                "referred_by": ref_code,
            })
        except IntegrityError:
            # Двойной тап / повтор запроса: запись уже создана параллельным запросом
            await db.rollback()
            existing = await participant_repo.get_by_user_and_giveaway(db, user_id, giveaway_id)
            if not existing:
                raise HTTPException(status_code=400, detail="Не удалось записать участие. Попробуйте ещё раз.")
            boost_url = await self._get_boost_url(db, giveaway, user_id)
            return {
                "status": "already_joined",
                "giveaway": {
                    "title": giveaway.title, "use_boosts": giveaway.use_boosts,
                    "use_invites": giveaway.use_invites, "boost_url": boost_url, "max_invites": giveaway.max_invites,
                },
                "participant": {
                    "referral_code": existing.referral_code, "invite_count": existing.invite_count,
                    "has_boosted": existing.has_boosted, "boost_count": getattr(existing, "boost_count", 0),
                },
            }

        if ref_code:
            await participant_repo.increment_invite(db, ref_code, giveaway_id)

        boost_url = await self._get_boost_url(db, giveaway, user_id)

        # Обновление счётчика на кнопке под постом
        await self._schedule_button_update(giveaway_id)

        return {
            "status": "success",
            "is_new": True,
            "giveaway": {
                "title": giveaway.title, "use_boosts": giveaway.use_boosts,
                "use_invites": giveaway.use_invites, "boost_url": boost_url, "max_invites": giveaway.max_invites,
            },
            "participant": {
                "referral_code": participant.referral_code, "invite_count": participant.invite_count,
                "has_boosted": participant.has_boosted, "boost_count": 0,
            },
        }

    async def _get_boost_url(self, db, giveaway, user_id: int = 0) -> str | None:
        """В MAX нет бустов каналов."""
        return None

    async def check_boost(self, db: AsyncSession, bot: MaxBot, giveaway_id: int, user_id: int) -> dict:
        raise HTTPException(status_code=400, detail="Бусты в MAX не поддерживаются")


participant_service = ParticipantService()
