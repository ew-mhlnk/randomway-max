from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update, func, case
from models import Participant
from repositories.base import BaseRepository

class ParticipantRepository(BaseRepository[Participant]):
    def __init__(self):
        super().__init__(Participant)

    async def get_by_user_and_giveaway(self, db: AsyncSession, user_id: int, giveaway_id: int) -> Participant | None:
        result = await db.execute(
            select(self.model).where(self.model.user_id == user_id, self.model.giveaway_id == giveaway_id)
            .order_by(self.model.id)
        )
        # .first(): даже если в старой базе остался дубль, вход в розыгрыш не должен падать
        return result.scalars().first()

    async def get_by_ref_code(self, db: AsyncSession, ref_code: str, giveaway_id: int) -> Participant | None:
        result = await db.execute(
            select(self.model).where(
                self.model.referral_code == ref_code, self.model.giveaway_id == giveaway_id)
        )
        return result.scalars().first()

    # 🚀 ИСПРАВЛЕНО: добавили giveaway_id, чтобы инвайты шли только в нужный розыгрыш
    async def increment_invite(self, db: AsyncSession, ref_code: str, giveaway_id: int) -> None:
        await db.execute(
            update(self.model)
            .where(
                self.model.referral_code == ref_code,
                self.model.giveaway_id == giveaway_id
            )
            .values(invite_count=self.model.invite_count + 1)
        )
        await db.commit()

    # 🚀 НОВЫЙ МЕТОД ДЛЯ ПОДСЧЕТА УЧАСТНИКОВ
    async def count_by_giveaway(self, db: AsyncSession, giveaway_id: int) -> int:
        result = await db.execute(select(func.count()).where(self.model.giveaway_id == giveaway_id))
        return result.scalar() or 0

    # Получить всех участников конкретного розыгрыша
    async def get_all_by_giveaway(self, db: AsyncSession, giveaway_id: int) -> list[Participant]:
        result = await db.execute(select(self.model).where(self.model.giveaway_id == giveaway_id))
        return list(result.scalars().all())

    # Получить победителей вместе с их юзернеймами (JOIN с таблицей User)
    async def get_winners_with_users(self, db: AsyncSession, giveaway_id: int):
        from models import User # Локальный импорт
        result = await db.execute(
            select(self.model, User)
            .join(User, self.model.user_id == User.telegram_id)
            .where(self.model.giveaway_id == giveaway_id, self.model.is_winner == True)
            .order_by(self.model.winner_place.asc().nulls_last(), self.model.id.asc())
        )
        return result.all() # Вернет список кортежей (Participant, User)

    # 🚀 ИСПРАВЛЕНО: считаем реальное число отданных бустов, а не людей
    async def get_analytics_stats(self, db: AsyncSession, giveaway_id: int) -> dict:
        result = await db.execute(
            select(
                func.count(self.model.id).label("total"),
                func.sum(case((self.model.is_active == False, 1), else_=0)).label("cheaters"),
                func.coalesce(func.sum(self.model.boost_count), 0).label("boosts")
            ).where(self.model.giveaway_id == giveaway_id)
        )
        row = result.fetchone()
        return {
            "total": row.total or 0,
            "cheaters": row.cheaters or 0,
            "boosts": row.boosts or 0
        }

participant_repo = ParticipantRepository()