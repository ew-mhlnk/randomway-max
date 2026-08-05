"""backend/api/__init__.py

Корневой роутер REST API мини-приложения. Префикс /api/v1 задан здесь один раз.
"""
from fastapi import APIRouter

from .giveaways import router as giveaways_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(giveaways_router)