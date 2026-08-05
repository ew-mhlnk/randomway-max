"""backend/services/giveaway_service.py

Логика розыгрышей. Срез №3: создание черновика и чтение.
Публикация поста в канал — следующий срез.
"""
from datetime import datetime, timezone

from sqlalchemy import select

from database import AsyncSessionLocal
from models import Giveaway, PostTemplate, Channel


class GiveawayError(Exception):
    """Бизнес-ошибка с сообщением для пользователя."""


async def create_giveaway(creator_id: int, data) -> dict:
    """Создаёт розыгрыш в статусе draft/scheduled. data — GiveawayPublishSchema."""
    async with AsyncSessionLocal() as db:
        # 1) Шаблон принадлежит создателю
        tpl = await db.scalar(
            select(PostTemplate).where(
                PostTemplate.id == data.template_id,
                PostTemplate.owner_id == creator_id,
            )
        )
        if tpl is None:
            raise GiveawayError("Шаблон поста не найден или принадлежит не вам")

        # 2) Каналы публикации: минимум один, все активные и принадлежат создателю
        if not data.publish_channels:
            raise GiveawayError("Укажите хотя бы один канал для публикации")

        all_ids = set(data.publish_channels) | set(data.sponsor_channels) | set(data.result_channels)
        rows = await db.scalars(
            select(Channel).where(
                Channel.chat_id.in_(all_ids),
                Channel.is_active == True,  # noqa: E712
            )
        )
        known = {c.chat_id: c for c in rows}

        for cid in data.publish_channels:
            ch = known.get(cid)
            if ch is None:
                raise GiveawayError(f"Канал {cid} не подключён к боту")
            if ch.owner_id != creator_id:
                raise GiveawayError(f"Канал «{ch.title}» принадлежит не вам")
        # Спонсорские/итоговые каналы должны быть подключены (бот проверяет подписку),
        # но могут принадлежать другим владельцам — это нормально.
        for cid in set(data.sponsor_channels) | set(data.result_channels):
            if cid not in known:
                raise GiveawayError(f"Канал {cid} не подключён к боту")

        # 3) Даты
        now = datetime.now(timezone.utc)
        if not data.start_immediately:
            if data.start_date is None:
                raise GiveawayError("Укажите дату старта или включите немедленный запуск")
            if data.start_date <= now:
                raise GiveawayError("Дата старта должна быть в будущем")
        if data.end_date is None:
            raise GiveawayError("Укажите дату завершения розыгрыша")
        if data.end_date <= now:
            raise GiveawayError("Дата завершения должна быть в будущем")
        if not data.start_immediately and data.start_date and data.end_date <= data.start_date:
            raise GiveawayError("Дата завершения должна быть позже даты старта")

        # 4) Создаём. Статусная модель как в TG-версии:
        #    draft → (publish) active → finished; отложенный = scheduled
        status = "scheduled" if not data.start_immediately else "draft"
        gw = Giveaway(
            creator_id=creator_id,
            title=data.title,
            template_id=data.template_id,
            button_text=data.button_text,
            button_emoji=data.button_emoji,
            mascot_id=data.mascot_id,
            sponsor_channel_ids=list(data.sponsor_channels),
            publish_channel_ids=list(data.publish_channels),
            result_channel_ids=list(data.result_channels),
            boost_channel_ids=[],          # MAX: бустов нет
            start_immediately=data.start_immediately,
            start_date=data.start_date,
            end_date=data.end_date,
            winners_count=data.winners_count,
            use_boosts=False,
            use_invites=data.use_invites,
            max_invites=data.max_invites,
            use_captcha=data.use_captcha,
            status=status,
            is_active=False,
        )
        db.add(gw)
        await db.commit()
        await db.refresh(gw)
        return _to_dict(gw)


async def get_giveaway(creator_id: int, giveaway_id: int) -> dict | None:
    async with AsyncSessionLocal() as db:
        gw = await db.scalar(
            select(Giveaway).where(
                Giveaway.id == giveaway_id,
                Giveaway.creator_id == creator_id,
                Giveaway.is_deleted == False,  # noqa: E712
            )
        )
        return _to_dict(gw) if gw else None


async def list_giveaways(creator_id: int) -> list[dict]:
    async with AsyncSessionLocal() as db:
        rows = await db.scalars(
            select(Giveaway)
            .where(
                Giveaway.creator_id == creator_id,
                Giveaway.is_deleted == False,  # noqa: E712
            )
            .order_by(Giveaway.id.desc())
        )
        return [_to_dict(g) for g in rows]


def _to_dict(g: Giveaway) -> dict:
    return {
        "id": g.id,
        "title": g.title,
        "status": g.status,
        "winners_count": g.winners_count,
        "start_date": g.start_date,
        "end_date": g.end_date,
        "publish_channels": list(g.publish_channel_ids or []),
        "sponsor_channels": list(g.sponsor_channel_ids or []),
    }