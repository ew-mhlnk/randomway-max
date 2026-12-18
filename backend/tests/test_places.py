"""Места победителей: раскладка после жребия и проверка ручного назначения."""
import pytest

from services.draw import assign_places, free_places, validate_assignments


def test_manual_1_and_3_random_fills_2():
    res = assign_places(3, {10: 1, 30: 3}, drawn=[77, 88])
    assert res == {10: 1, 30: 3, 77: 2}


def test_only_second_place_manual():
    res = assign_places(3, {20: 2}, drawn=[5, 6, 7])
    assert res == {20: 2, 5: 1, 6: 3}


def test_manual_winner_not_taken_twice_by_random():
    res = assign_places(3, {10: 1}, drawn=[10, 11, 12])
    assert res == {10: 1, 11: 2, 12: 3}
    assert sorted(res.values()) == [1, 2, 3]


def test_legacy_winner_without_place_gets_top_free():
    res = assign_places(3, {50: None, 60: 1}, drawn=[70])
    assert res == {60: 1, 50: 2, 70: 3}


def test_not_enough_people():
    assert assign_places(3, {}, drawn=[1]) == {1: 1}


def test_free_places():
    assert free_places(4, [2, 4]) == [1, 3]


def test_validation_errors():
    ids = [1, 2, 3]
    with pytest.raises(ValueError):
        validate_assignments([(1, 4)], 3, ids)
    with pytest.raises(ValueError):
        validate_assignments([(1, 0)], 3, ids)
    with pytest.raises(ValueError):
        validate_assignments([(1, 1), (2, 1)], 3, ids)
    with pytest.raises(ValueError):
        validate_assignments([(1, 1), (1, 2)], 3, ids)
    with pytest.raises(ValueError):
        validate_assignments([(9, 1)], 3, ids)
    with pytest.raises(ValueError):
        validate_assignments([(1, 1)], 3, ids, require_all=True)
    validate_assignments([(1, 1), (3, 3)], 3, ids)
