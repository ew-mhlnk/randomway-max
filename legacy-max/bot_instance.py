"""backend/bot_instance.py

Синглтоны Bot и Dispatcher для MAX. Вынесены отдельно, чтобы и main.py,
и celery-задачи (позже) импортировали один и тот же bot без циклов.

FSM-хранилище (Redis) подключим в срезе с каналами/постами, где реально
понадобится пошаговый ввод. Пока — контекст по умолчанию (memory).
"""
from maxapi import Bot, Dispatcher
from config import settings

bot = Bot(settings.max_bot_token)
dp = Dispatcher()