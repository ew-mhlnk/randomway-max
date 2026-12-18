"""
test_join.py — тесты вступления в розыгрыш.

Проверяем что:
- Подписанные пользователи могут вступить
- Неподписанные получают список каналов для подписки
- Нельзя вступить дважды
- Нельзя вступить в завершённый розыгрыш
"""

import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from tests.conftest import (
    create_test_user,
    create_test_channel,
    create_test_template,
    create_test_giveaway,
    create_test_participant,
    get_participant,
)

pytestmark = pytest.mark.asyncio


class TestSubscriptionCheck:
    """
    Группа тестов: проверка подписок при вступлении.
    """

    async def test_subscribed_user_can_join(self, test_db, mock_bot):
        """
        Тест: подписанный пользователь успешно вступает.
        
        mock_bot по умолчанию возвращает status="member" (подписан).
        Пользователь должен стать участником.
        """
        await create_test_user(test_db, telegram_id=1)
        channel = await create_test_channel(test_db, owner_id=1, channel_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db,
            creator_id=1,
            template_id=template.id,
            sponsor_channel_ids=[channel.id],  # требуем подписку на канал
        )

        # Создаём пользователя который хочет вступить
        await create_test_user(test_db, telegram_id=9001)

        from services.participant_service import ParticipantService
        service = ParticipantService()

        result = await service.join_giveaway(
            db=test_db,
            bot=mock_bot,  # mock_bot говорит что пользователь подписан
            giveaway_id=giveaway.id,
            user_id=9001,
        )

        # Проверяем результат
        assert result["status"] == "success", \
            f"Ожидали 'success', получили '{result['status']}'"

        # Проверяем что участник появился в БД
        participant = await get_participant(test_db, user_id=9001, giveaway_id=giveaway.id)
        assert participant is not None, "Участник не был создан в БД"

    async def test_unsubscribed_user_gets_channel_list(self, test_db, mock_bot_unsubscribed):
        """
        Тест: неподписанный пользователь получает список каналов.
        
        mock_bot_unsubscribed возвращает status="left" (не подписан).
        Пользователь должен получить список каналов, а не стать участником.
        """
        await create_test_user(test_db, telegram_id=1)
        channel = await create_test_channel(test_db, owner_id=1, channel_id=2)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db,
            creator_id=1,
            template_id=template.id,
            sponsor_channel_ids=[channel.id],
        )

        await create_test_user(test_db, telegram_id=9002)

        from services.participant_service import ParticipantService
        service = ParticipantService()

        result = await service.join_giveaway(
            db=test_db,
            bot=mock_bot_unsubscribed,  # этот бот говорит что пользователь НЕ подписан
            giveaway_id=giveaway.id,
            user_id=9002,
        )

        # Должны получить статус missing_subscriptions
        assert result["status"] == "missing_subscriptions", \
            f"Ожидали 'missing_subscriptions', получили '{result['status']}'"

        # В ответе должен быть список каналов
        assert "channels" in result, "В ответе нет списка каналов"
        assert len(result["channels"]) > 0, "Список каналов пустой"

        # Участник НЕ должен быть создан в БД
        participant = await get_participant(test_db, user_id=9002, giveaway_id=giveaway.id)
        assert participant is None, \
            "Неподписанный пользователь стал участником — это баг!"

    async def test_no_sponsor_channels_anyone_can_join(self, test_db, mock_bot):
        """
        Тест: если нет каналов-спонсоров — любой может вступить.
        
        Некоторые розыгрыши не требуют подписок.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db,
            creator_id=1,
            template_id=template.id,
            sponsor_channel_ids=[],  # нет требований к подпискам
        )

        await create_test_user(test_db, telegram_id=9003)

        from services.participant_service import ParticipantService
        service = ParticipantService()

        result = await service.join_giveaway(
            db=test_db,
            bot=mock_bot,
            giveaway_id=giveaway.id,
            user_id=9003,
        )

        assert result["status"] == "success", \
            f"Без каналов-спонсоров любой должен вступить, получили '{result['status']}'"

    async def test_multiple_channels_all_required(self, test_db):
        """
        Тест: если каналов несколько — пользователь должен быть подписан на ВСЕ.
        
        Сценарий:
        - Розыгрыш требует подписки на 3 канала
        - Пользователь подписан только на 2
        - Должен получить список незакрытых каналов
        """
        await create_test_user(test_db, telegram_id=1)

        # Создаём 3 канала
        ch1 = await create_test_channel(test_db, owner_id=1, channel_id=10)
        ch2 = await create_test_channel(test_db, owner_id=1, channel_id=11)
        ch3 = await create_test_channel(test_db, owner_id=1, channel_id=12)

        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db,
            creator_id=1,
            template_id=template.id,
            sponsor_channel_ids=[ch1.id, ch2.id, ch3.id],
        )

        await create_test_user(test_db, telegram_id=9004)

        # Создаём бота который на первые два канала говорит "подписан",
        # а на третий — "не подписан"
        bot_partial = AsyncMock()

        def get_member_side_effect(chat_id, user_id):
            member = MagicMock()
            # Третий канал — не подписан
            if chat_id == ch3.telegram_id:
                member.status = "left"
            else:
                member.status = "member"
            return member

        bot_partial.get_chat_member = AsyncMock(side_effect=get_member_side_effect)
        bot_partial.export_chat_invite_link = AsyncMock(return_value="https://t.me/+test")
        bot_partial.create_chat_invite_link = AsyncMock(return_value=MagicMock(invite_link="https://t.me/+test"))

        from services.participant_service import ParticipantService
        service = ParticipantService()

        result = await service.join_giveaway(
            db=test_db,
            bot=bot_partial,
            giveaway_id=giveaway.id,
            user_id=9004,
        )

        assert result["status"] == "missing_subscriptions"

        # Должен быть только один канал в списке (третий)
        assert len(result["channels"]) == 1, \
            f"Ожидали 1 незакрытый канал, получили {len(result['channels'])}"


class TestDuplicateJoin:
    """
    Группа тестов: повторное вступление.
    """

    async def test_cannot_join_twice(self, test_db, mock_bot):
        """
        Тест: нельзя вступить в розыгрыш дважды.
        
        При повторном вступлении должен возвращаться статус 'already_joined',
        а не создаваться второй участник.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id
        )

        await create_test_user(test_db, telegram_id=9005)

        from services.participant_service import ParticipantService
        service = ParticipantService()

        # Первое вступление
        result1 = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=9005,
        )
        assert result1["status"] == "success"

        # Второе вступление
        result2 = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=9005,
        )
        assert result2["status"] == "already_joined", \
            f"При повторном вступлении ожидали 'already_joined', получили '{result2['status']}'"

        # В БД должна быть ровно одна запись
        from sqlalchemy import select, func
        from models import Participant
        count = await test_db.scalar(
            select(func.count(Participant.id)).where(
                Participant.user_id == 9005,
                Participant.giveaway_id == giveaway.id,
            )
        )
        assert count == 1, f"В БД должна быть 1 запись участника, нашли {count}"

    async def test_already_joined_returns_participant_data(self, test_db, mock_bot):
        """
        Тест: при повторном вступлении возвращаются данные об участии.
        
        Это нужно чтобы показать пользователю его реферальный код
        и количество инвайтов даже если он уже участвует.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id
        )

        await create_test_user(test_db, telegram_id=9006)

        from services.participant_service import ParticipantService
        service = ParticipantService()

        # Вступаем первый раз
        await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=9006,
        )

        # Вступаем повторно
        result = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=9006,
        )

        # В ответе должны быть данные участника
        assert "participant" in result, "В ответе нет данных участника"
        assert "referral_code" in result["participant"], "Нет реферального кода"


class TestInactiveGiveaway:
    """
    Группа тестов: попытка вступить в неактивный розыгрыш.
    """

    async def test_cannot_join_completed_giveaway(self, test_db, mock_bot):
        """
        Тест: нельзя вступить в завершённый розыгрыш.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)

        # Создаём завершённый розыгрыш
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id,
            status="completed",  # уже завершён
        )

        await create_test_user(test_db, telegram_id=9007)

        from services.participant_service import ParticipantService
        from fastapi import HTTPException

        service = ParticipantService()

        # Должно выбросить исключение (HTTPException с кодом 400)
        with pytest.raises(HTTPException) as exc_info:
            await service.join_giveaway(
                db=test_db, bot=mock_bot,
                giveaway_id=giveaway.id, user_id=9007,
            )

        assert exc_info.value.status_code == 400, \
            f"Ожидали код 400, получили {exc_info.value.status_code}"