"""
test_referral.py — тесты реферальной системы.

Реферальная система: пользователь получает ссылку,
делится ей с другом. Когда друг вступает — у пользователя
увеличивается invite_count, что даёт больше шансов на победу.

Проверяем:
- Засчитывается ли инвайт когда приходит по реферальной ссылке
- Не засчитывается ли инвайт повторно
- Реферальный код уникален для каждого участника
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from sqlalchemy import select

from tests.conftest import (
    create_test_user,
    create_test_channel,
    create_test_template,
    create_test_giveaway,
    create_test_participant,
    get_participant,
)
from models import Participant

pytestmark = pytest.mark.asyncio


class TestReferralCounting:
    """
    Группа тестов: подсчёт приглашений.
    """

    async def test_invite_count_increases_when_friend_joins(self, test_db, mock_bot):
        """
        Тест: когда друг вступает по реферальной ссылке,
        у пригласившего увеличивается invite_count.
        
        Сценарий:
        1. Пользователь А вступает в розыгрыш (invite_count = 0)
        2. Пользователь А делится своим referral_code
        3. Пользователь Б вступает с ref_code от А
        4. У А должен стать invite_count = 1
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id, use_invites=True
        )

        # Пользователь А вступает
        await create_test_user(test_db, telegram_id=8001)
        from services.participant_service import ParticipantService
        service = ParticipantService()

        result_a = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8001,
        )
        assert result_a["status"] == "success"

        # Получаем реферальный код пользователя А
        ref_code_a = result_a["participant"]["referral_code"]
        assert ref_code_a, "Реферальный код не создан"

        # Пользователь Б вступает по ссылке А
        await create_test_user(test_db, telegram_id=8002)
        result_b = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8002,
            ref_code=ref_code_a,  # используем код А
        )
        assert result_b["status"] == "success"

        # Проверяем что у А увеличился invite_count
        participant_a = await get_participant(test_db, user_id=8001, giveaway_id=giveaway.id)
        assert participant_a.invite_count == 1, \
            f"После приглашения друга invite_count должен быть 1, получили {participant_a.invite_count}"

    async def test_invite_not_counted_twice_for_same_friend(self, test_db, mock_bot):
        """
        Тест: один и тот же друг не может засчитаться дважды.
        
        Это защита от накрутки: пользователь Б не может
        вступить дважды, значит инвайт засчитывается только раз.
        
        (Система join уже не даёт вступить дважды, но проверяем
        что инвайт тоже не удваивается)
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id, use_invites=True
        )

        await create_test_user(test_db, telegram_id=8003)
        from services.participant_service import ParticipantService
        service = ParticipantService()

        # А вступает
        result_a = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8003,
        )
        ref_code_a = result_a["participant"]["referral_code"]

        # Б вступает по ссылке А (первый раз)
        await create_test_user(test_db, telegram_id=8004)
        await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8004,
            ref_code=ref_code_a,
        )

        # Б пытается вступить снова (второй раз — уже в системе)
        await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8004,
            ref_code=ref_code_a,
        )

        # Проверяем: у А должен быть invite_count = 1, а не 2
        participant_a = await get_participant(test_db, user_id=8003, giveaway_id=giveaway.id)
        assert participant_a.invite_count == 1, \
            f"Инвайт засчитался дважды! invite_count = {participant_a.invite_count}, ожидали 1"

    async def test_invalid_ref_code_still_allows_join(self, test_db, mock_bot):
        """
        Тест: невалидный реферальный код не блокирует вступление.
        
        Если кто-то передал несуществующий ref_code —
        пользователь всё равно должен вступить, просто без начисления инвайта.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id
        )

        await create_test_user(test_db, telegram_id=8005)

        from services.participant_service import ParticipantService
        service = ParticipantService()

        # Вступаем с несуществующим ref_code
        result = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8005,
            ref_code="INVALIDCODE",  # такого кода нет в системе
        )

        # Всё равно должны вступить
        assert result["status"] == "success", \
            f"Невалидный ref_code заблокировал вступление: '{result['status']}'"

        # Участник создан
        participant = await get_participant(test_db, user_id=8005, giveaway_id=giveaway.id)
        assert participant is not None

    async def test_multiple_friends_all_counted(self, test_db, mock_bot):
        """
        Тест: если пользователь пригласил 3 друзей — invite_count = 3.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id,
            use_invites=True,
        )

        # Пользователь А вступает
        await create_test_user(test_db, telegram_id=8010)
        from services.participant_service import ParticipantService
        service = ParticipantService()

        result_a = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8010,
        )
        ref_code_a = result_a["participant"]["referral_code"]

        # 3 друга вступают по ссылке А
        for friend_id in [8011, 8012, 8013]:
            await create_test_user(test_db, telegram_id=friend_id)
            await service.join_giveaway(
                db=test_db, bot=mock_bot,
                giveaway_id=giveaway.id, user_id=friend_id,
                ref_code=ref_code_a,
            )

        # У А должно быть 3 инвайта
        participant_a = await get_participant(test_db, user_id=8010, giveaway_id=giveaway.id)
        assert participant_a.invite_count == 3, \
            f"Ожидали 3 инвайта, получили {participant_a.invite_count}"


class TestReferralCode:
    """
    Группа тестов: реферальные коды.
    """

    async def test_referral_code_is_unique_per_participant(self, test_db, mock_bot):
        """
        Тест: у каждого участника свой уникальный реферальный код.
        
        Если коды одинаковые — система перепутает кому начислять инвайты.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id
        )

        from services.participant_service import ParticipantService
        service = ParticipantService()

        ref_codes = set()
        for user_id in range(8020, 8030):  # 10 участников
            await create_test_user(test_db, telegram_id=user_id)
            result = await service.join_giveaway(
                db=test_db, bot=mock_bot,
                giveaway_id=giveaway.id, user_id=user_id,
            )
            code = result["participant"]["referral_code"]
            ref_codes.add(code)

        # Должно быть 10 уникальных кодов
        assert len(ref_codes) == 10, \
            f"Не все реферальные коды уникальны! Уникальных: {len(ref_codes)}, ожидали 10"

    async def test_referral_code_has_correct_length(self, test_db, mock_bot):
        """
        Тест: реферальный код имеет правильную длину (8 символов).
        
        Из модели: `''.join(secrets.choice(alphabet) for _ in range(8))`
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id
        )

        await create_test_user(test_db, telegram_id=8030)

        from services.participant_service import ParticipantService
        service = ParticipantService()

        result = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8030,
        )

        ref_code = result["participant"]["referral_code"]
        assert len(ref_code) == 8, \
            f"Реферальный код должен быть 8 символов, получили {len(ref_code)}: '{ref_code}'"

    async def test_self_referral_is_ignored(self, test_db, mock_bot):
        """
        Тест: пользователь не может сам себя пригласить.
        
        Сценарий: пользователь вступил, взял свой ref_code,
        вышел (технически) и попытался вступить снова со своим кодом.
        
        Но join не даёт вступить дважды (статус already_joined),
        так что самоинвайт невозможен физически.
        Этот тест документирует это поведение.
        """
        await create_test_user(test_db, telegram_id=1)
        template = await create_test_template(test_db, owner_id=1)
        giveaway = await create_test_giveaway(
            test_db, creator_id=1, template_id=template.id
        )

        await create_test_user(test_db, telegram_id=8040)

        from services.participant_service import ParticipantService
        service = ParticipantService()

        # Вступаем первый раз
        result1 = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8040,
        )
        my_ref_code = result1["participant"]["referral_code"]

        # Пытаемся вступить повторно со своим кодом
        result2 = await service.join_giveaway(
            db=test_db, bot=mock_bot,
            giveaway_id=giveaway.id, user_id=8040,
            ref_code=my_ref_code,
        )

        # Получаем already_joined — самоинвайт невозможен
        assert result2["status"] == "already_joined"

        # invite_count не увеличился
        participant = await get_participant(test_db, user_id=8040, giveaway_id=giveaway.id)
        assert participant.invite_count == 0, \
            f"Самоинвайт засчитался! invite_count = {participant.invite_count}"