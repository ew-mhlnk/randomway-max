"""backend/services/draw.py

Чистая логика жребия — без Telegram и БД, чтобы её можно было тестировать отдельно.
"""
import random
from typing import Awaitable, Callable, Iterable

MAX_BOOST_WEIGHT = 10


def participant_weight(invite_count: int, boost_count: int, *,
                       use_boosts: bool, use_invites: bool, max_invites: int) -> int:
    """1 базовый шанс + бусты (не больше 10) + приглашённые (не больше лимита розыгрыша)."""
    boosts = min(max(boost_count or 0, 0), MAX_BOOST_WEIGHT) if use_boosts else 0
    invites = min(max(invite_count or 0, 0), max(max_invites or 0, 0)) if use_invites else 0
    return 1 + boosts + invites


def weighted_order(weights: dict[int, int], rng: random.Random | None = None) -> list[int]:
    """Случайный порядок участников с учётом весов (без повторов).

    Алгоритм Эфраимидиса–Спиракиса: ключ = u ** (1 / вес). Участник с весом 5
    оказывается первым в 5 раз чаще участника с весом 1 — так же, как если бы
    его положили в шапку пять раз.
    """
    rng = rng or random.SystemRandom()
    keyed = []
    for uid, w in weights.items():
        if w <= 0:
            continue
        u = rng.random() or 1e-12
        keyed.append((u ** (1.0 / w), uid))
    keyed.sort(reverse=True)
    return [uid for _, uid in keyed]


async def pick_winners(
    order: Iterable[int],
    need: int,
    check: Callable[[int], Awaitable[bool | None]] | None,
) -> tuple[list[int], list[int]]:
    """Идём по порядку и берём первых `need`, кто прошёл проверку.

    check(uid) -> True  — подписан, берём
                  False — не подписан, пропускаем (и он попадает в rejected)
                  None  — Telegram не ответил, откладываем и идём дальше
    Отложенных пробуем ещё раз в конце, если победителей не хватило.
    Проверяем только столько людей, сколько реально нужно.
    """
    winners: list[int] = []
    rejected: list[int] = []
    deferred: list[int] = []
    if need <= 0:
        return winners, rejected

    for uid in order:
        if len(winners) >= need:
            break
        res = True if check is None else await check(uid)
        if res is True:
            winners.append(uid)
        elif res is False:
            rejected.append(uid)
        else:
            deferred.append(uid)

    for uid in deferred:
        if len(winners) >= need:
            break
        res = await check(uid) if check else True
        if res is True:
            winners.append(uid)
        elif res is False:
            rejected.append(uid)

    return winners, rejected
