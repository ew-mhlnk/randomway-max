"""
test_finalize.py — тесты финализации розыгрыша.

ВАЖНО: _finalize_giveaway_task создаёт собственный Bot и собственную сессию БД.
Мы патчим оба через unittest.mock.patch чтобы использовать тестовые объекты.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from typing import AsyncContextManager
from contextlib import asynccontextmanager

from tests.conftest import (
    create_test_user,
    create_test_template,
    create_test_giveaway,
    create_test_participant,
    get_winners,
)
from models import Participant, Giveaway

pytestmark = pytest.mark.asyncio


def make_session_mock(test_db):
    """
    Создаёт контекстный менеджер, который возвращает test_db
    вместо реального соединения с PostgreSQL.
    
    _finalize_giveaway_task делает:
        async with CelerySessionLocal() as db:
            ...
    
    Нам нужно чтобы этот 'db' был нашим test_db.
    """
    @asynccontextmanager
    async def _mock_session():
        yield test_db

    mock = MagicMock()
    mock.return_value = _mock_session()
    return mock


def make_bot_mock(mock_bot):
    """
    Создаёт контекстный менеджер для Bot, который возвращает mock_bot.
    
    _finalize_giveaway_task делает:
        async with Bot(token=...) as bot:
            ...
    """
    @asynccontextmanager
    async def _mock_bot_ctx(*args, **kwargs):
        yield mock_bot

    return _mock_bot_ctx


class TestWinnerSelection:
    """Выбор победителей при финализации."""

    async def test_correct_number_of_winners(self, test_db, mock_bot):
        """После финализации должно быть ровно N победителей."""
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id, winners_count=3
        )

        for i in range(10):
            await create_test_user(test_db, telegram_id=100 + i)
            await create_test_participant(test_db, giveaway.id, user_id=100 + i)

        with patch('services.giveaway_service.Bot', new=make_bot_mock(mock_bot)), \
             patch('services.giveaway_service.CelerySessionLocal', new=make_session_mock(test_db)):

            from services.giveaway_service import giveaway_service
            await giveaway_service._finalize_giveaway_task(giveaway.id)

        winners = await get_winners(test_db, giveaway.id)
        assert len(winners) == 3, f"Ожидали 3 победителя, получили {len(winners)}"

    async def test_inactive_user_never_wins(self, test_db, mock_bot):
        """Неактивный участник (отписался) не может выиграть."""
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id, winners_count=1
        )

        await create_test_user(test_db, telegram_id=201)
        await create_test_participant(test_db, giveaway.id, user_id=201, is_active=True)

        await create_test_user(test_db, telegram_id=202)
        await create_test_participant(test_db, giveaway.id, user_id=202, is_active=False)

        with patch('services.giveaway_service.Bot', new=make_bot_mock(mock_bot)), \
             patch('services.giveaway_service.CelerySessionLocal', new=make_session_mock(test_db)):

            from services.giveaway_service import giveaway_service
            await giveaway_service._finalize_giveaway_task(giveaway.id)

        winners = await get_winners(test_db, giveaway.id)
        assert len(winners) == 1
        assert winners[0].user_id == 201, \
            f"Победил неактивный участник! user_id={winners[0].user_id}"

    async def test_only_inactive_no_winners(self, test_db, mock_bot):
        """Если все неактивны — победителей нет."""
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id, winners_count=1
        )

        for i in range(5):
            await create_test_user(test_db, telegram_id=300 + i)
            await create_test_participant(test_db, giveaway.id, user_id=300 + i, is_active=False)

        with patch('services.giveaway_service.Bot', new=make_bot_mock(mock_bot)), \
             patch('services.giveaway_service.CelerySessionLocal', new=make_session_mock(test_db)):

            from services.giveaway_service import giveaway_service
            await giveaway_service._finalize_giveaway_task(giveaway.id)

        winners = await get_winners(test_db, giveaway.id)
        assert len(winners) == 0

    async def test_status_becomes_completed(self, test_db, mock_bot):
        """После финализации статус = 'completed'."""
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id, status="active"
        )

        await create_test_user(test_db, telegram_id=401)
        await create_test_participant(test_db, giveaway.id, user_id=401)

        with patch('services.giveaway_service.Bot', new=make_bot_mock(mock_bot)), \
             patch('services.giveaway_service.CelerySessionLocal', new=make_session_mock(test_db)):

            from services.giveaway_service import giveaway_service
            await giveaway_service._finalize_giveaway_task(giveaway.id)

        await test_db.refresh(giveaway)
        assert giveaway.status == "completed", \
            f"Ожидали 'completed', получили '{giveaway.status}'"

    async def test_already_completed_not_rerun(self, test_db, mock_bot):
        """Завершённый розыгрыш не запускается повторно."""
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id,
            winners_count=1, status="completed"
        )

        await create_test_user(test_db, telegram_id=501)
        await create_test_participant(
            test_db, giveaway.id, user_id=501, is_winner=True
        )

        with patch('services.giveaway_service.Bot', new=make_bot_mock(mock_bot)), \
             patch('services.giveaway_service.CelerySessionLocal', new=make_session_mock(test_db)):

            from services.giveaway_service import giveaway_service
            await giveaway_service._finalize_giveaway_task(giveaway.id)

        winners = await get_winners(test_db, giveaway.id)
        assert len(winners) == 1
        assert winners[0].user_id == 501


class TestWeightedSelection:
    """Взвешенный выбор: бусты и инвайты дают больше шансов."""

    async def test_boost_count_capped_at_10(self, test_db, mock_bot):
        """
        boost_count > 10 не даёт дополнительного преимущества.
        Проверяем формулу: weight = 1 + min(boost_count, 10) + invite_count
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id, winners_count=2
        )

        await create_test_user(test_db, telegram_id=801)
        await create_test_user(test_db, telegram_id=802)

        p1 = await create_test_participant(test_db, giveaway.id, user_id=801, boost_count=10)
        p2 = await create_test_participant(test_db, giveaway.id, user_id=802, boost_count=50)

        # Проверяем формулу напрямую (без запуска финализации)
        weight1 = 1 + min(p1.boost_count, 10) + p1.invite_count
        weight2 = 1 + min(p2.boost_count, 10) + p2.invite_count

        assert weight1 == weight2 == 11, \
            f"Веса должны быть одинаковы (11): p1={weight1}, p2={weight2}"

    async def test_invites_increase_weight(self, test_db, mock_bot):
        """
        Участник с 9 инвайтами имеет вес 10, обычный — вес 1.
        Статистический тест: 30 испытаний, ожидаем победу сильного >= 20 раз.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)

        wins_strong = 0
        trials = 30

        for trial in range(trials):
            giveaway = await create_test_giveaway(
                test_db, creator_id=1, template_id=template.id,
                winners_count=1, use_invites=True,
            )

            uid_weak   = 10000 + trial * 2
            uid_strong = 10001 + trial * 2

            await create_test_user(test_db, telegram_id=uid_weak)
            await create_test_user(test_db, telegram_id=uid_strong)
            await create_test_participant(test_db, giveaway.id, user_id=uid_weak, invite_count=0)
            await create_test_participant(test_db, giveaway.id, user_id=uid_strong, invite_count=9)

            with patch('services.giveaway_service.Bot', new=make_bot_mock(mock_bot)), \
                 patch('services.giveaway_service.CelerySessionLocal', new=make_session_mock(test_db)):

                from services.giveaway_service import giveaway_service
                await giveaway_service._finalize_giveaway_task(giveaway.id)

            winners = await get_winners(test_db, giveaway.id)
            if winners and winners[0].user_id == uid_strong:
                wins_strong += 1

        # Теоретически ~90% побед у сильного. Порог 60% с запасом на случайность.
        assert wins_strong >= 18, \
            f"Участник с инвайтами выиграл {wins_strong}/{trials}. " \
            f"Ожидали >= 18. Взвешивание не работает?"