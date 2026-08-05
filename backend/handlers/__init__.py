"""backend/handlers/__init__.py

Единая точка подключения всех роутеров бота к Dispatcher.
ВАЖНО: posts_router — последним, потому что в нём есть catch-all хендлер
текста (для режима создания поста), который не должен перехватывать команды
других роутеров.
"""
from .start import router as start_router
from .channels import router as channels_router
from .publish import router as publish_router
from .posts import router as posts_router


def setup_handlers(dp) -> None:
    dp.include_routers(
        start_router,
        channels_router,
        publish_router,
        posts_router,   # последним — из-за catch-all
    )