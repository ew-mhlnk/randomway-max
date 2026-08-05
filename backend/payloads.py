"""backend/payloads.py

Типизированные payload'ы callback-кнопок (maxapi CallbackPayload).
Выделены в отдельный модуль, чтобы их использовали и публикация (создание
кнопки), и обработчики нажатий, без циклических импортов.
"""
from maxapi.filters.callback_payload import CallbackPayload


class JoinPayload(CallbackPayload, prefix="join"):
    """Кнопка «Участвовать» под постом розыгрыша."""
    giveaway_id: int