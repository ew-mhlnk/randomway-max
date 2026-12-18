"""backend/tests/test_draw.py — жребий: веса и отбор с проверкой подписки."""
import random
from collections import Counter

import pytest

from services.draw import participant_weight, weighted_order, pick_winners


def test_weight_limits():
    # бусты не больше 10, приглашения не больше лимита розыгрыша
    assert participant_weight(50, 30, use_boosts=True, use_invites=True, max_invites=10) == 21
    assert participant_weight(50, 30, use_boosts=False, use_invites=False, max_invites=10) == 1
    assert participant_weight(3, 0, use_boosts=True, use_invites=True, max_invites=10) == 4


def test_weights_change_chances():
    """Участник с весом 5 должен оказываться первым примерно в 5 раз чаще."""
    rng = random.Random(42)
    first = Counter(weighted_order({1: 1, 2: 5, 3: 1, 4: 1}, rng)[0] for _ in range(20000))
    assert 0.59 < first[2] / 20000 < 0.66          # ожидаем 5/8 = 0.625
    for uid in (1, 3, 4):
        assert 0.10 < first[uid] / 20000 < 0.15    # ожидаем 1/8 = 0.125


def test_order_has_no_duplicates():
    order = weighted_order({i: (i % 7) + 1 for i in range(200)}, random.Random(1))
    assert sorted(order) == list(range(200))


@pytest.mark.asyncio
async def test_pick_skips_unsubscribed_and_checks_only_needed():
    checked = []

    async def check(uid):
        checked.append(uid)
        return uid != 2          # 2 не подписан

    winners, rejected = await pick_winners([2, 1, 4, 5, 6], 2, check)
    assert winners == [1, 4]
    assert rejected == [2]
    assert checked == [2, 1, 4]  # остальных не трогаем


@pytest.mark.asyncio
async def test_pick_retries_deferred_when_not_enough():
    calls = Counter()

    async def check(uid):
        calls[uid] += 1
        return None if calls[uid] == 1 else True   # первый раз Telegram «не ответил»

    winners, rejected = await pick_winners([1, 2], 2, check)
    assert winners == [1, 2] and rejected == []


@pytest.mark.asyncio
async def test_pick_without_check():
    winners, _ = await pick_winners([3, 1, 2], 2, None)
    assert winners == [3, 1]
