"""backend/api/__init__.py

Корневой роутер REST API мини-приложения. Пока пуст — наполним в срезах
«создание розыгрыша», «участие» и т.д. Префикс /api/v1 задан здесь один раз.
"""
from fastapi import APIRouter

api_router = APIRouter(prefix="/api/v1")

# В следующих срезах:
# from .giveaways import router as giveaways_router
# api_router.include_router(giveaways_router)