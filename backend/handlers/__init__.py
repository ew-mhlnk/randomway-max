"""backend/handlers/__init__.py

Единая точка подключения всех роутеров бота к Dispatcher.
По мере роста добавляем сюда новые роутеры (channels, posts, callbacks, members).
"""
from .start import router as start_router


def setup_handlers(dp) -> None:
    dp.include_routers(start_router)