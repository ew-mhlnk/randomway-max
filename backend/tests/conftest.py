"""
backend/tests/conftest.py

Полный рабочий конфиг для тестов.
Использует SQLite в памяти — не нужен PostgreSQL.
"""

import sys
import os
import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, MagicMock
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

# =====================================================================
# ПАТЧИ ДЛЯ СОВМЕСТИМОСТИ SQLite ↔ PostgreSQL моделей
# =====================================================================

from sqlalchemy import JSON, BigInteger, event
from sqlalchemy.ext.compiler import compiles
import sqlalchemy.dialects.postgresql as pg_dialect

# 1. PostgreSQL ARRAY → JSON (SQLite не знает ARRAY)
class _ArrayAsJson(JSON):
    """Заменяем PostgreSQL ARRAY на JSON для SQLite."""
    pass

pg_dialect.ARRAY = _ArrayAsJson

# 2. BigInteger → INTEGER для SQLite (иначе автоинкремент не работает)
@compiles(BigInteger, 'sqlite')
def compile_big_int_sqlite(type_, compiler, **kw):
    return 'INTEGER'

# =====================================================================
# ИМПОРТЫ ПРОЕКТА (после патчей!)
# =====================================================================

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import Base
from models import User, Channel, PostTemplate, Giveaway, Participant

# =====================================================================
# КОНФИГУРАЦИЯ PYTEST-ASYNCIO
# =====================================================================

# Для pytest-asyncio >= 0.21 нужно явно указывать режим
# Добавьте в pytest.ini или pyproject.toml:
# [pytest]
# asyncio_mode = auto
#
# Либо используем маркер на каждый тест/класс.

# =====================================================================
# ФИКСТУРА: БАЗА ДАННЫХ В ПАМЯТИ
# =====================================================================

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture(scope="function")
async def test_db():
    """
    Создаёт чистую БД в памяти для каждого теста.
    StaticPool — одно соединение на всё время теста,
    иначе SQLite :memory: создаёт новую БД при каждом connect().
    """
    test_engine = create_async_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        # echo=True,  # раскомментировать для дебага SQL
    )
    TestingSessionLocal = async_sessionmaker(
        bind=test_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    try:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with TestingSessionLocal() as session:
            yield session

    finally:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await test_engine.dispose()


# =====================================================================
# ФИКСТУРЫ: МОКИ БОТОВ
# =====================================================================

@pytest.fixture
def mock_bot():
    """
    Бот-заглушка: пользователь ПОДПИСАН на все каналы.
    get_chat_member возвращает status="member".
    """
    bot = AsyncMock()

    # Подписан
    member_mock = MagicMock()
    member_mock.status = "member"
    bot.get_chat_member = AsyncMock(return_value=member_mock)

    # get_me
    me_mock = MagicMock()
    me_mock.username = "testbot"
    me_mock.id = 123456789
    bot.get_me = AsyncMock(return_value=me_mock)

    # Прочие методы
    bot.export_chat_invite_link = AsyncMock(return_value="https://t.me/+testlink")
    bot.create_chat_invite_link = AsyncMock(return_value=MagicMock(invite_link="https://t.me/+testlink"))
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=1))
    bot.send_document = AsyncMock()

    # Бусты (по умолчанию — нет)
    boosts_mock = MagicMock()
    boosts_mock.boosts = []
    bot.get_user_chat_boosts = AsyncMock(return_value=boosts_mock)

    # Контекстный менеджер (для async with Bot(...) as bot:)
    bot.__aenter__ = AsyncMock(return_value=bot)
    bot.__aexit__ = AsyncMock(return_value=None)

    return bot


@pytest.fixture
def mock_bot_unsubscribed():
    """
    Бот-заглушка: пользователь НЕ ПОДПИСАН.
    get_chat_member возвращает status="left".
    """
    bot = AsyncMock()

    member_mock = MagicMock()
    member_mock.status = "left"
    bot.get_chat_member = AsyncMock(return_value=member_mock)

    me_mock = MagicMock()
    me_mock.username = "testbot"
    me_mock.id = 123456789
    bot.get_me = AsyncMock(return_value=me_mock)

    bot.export_chat_invite_link = AsyncMock(return_value="https://t.me/+testlink")

    bot.create_chat_invite_link = AsyncMock(return_value=MagicMock(invite_link="https://t.me/+testlink"))
    bot.send_message = AsyncMock(return_value=MagicMock(message_id=1))

    bot.__aenter__ = AsyncMock(return_value=bot)
    bot.__aexit__ = AsyncMock(return_value=None)

    return bot


@pytest.fixture
def mock_bot_with_boosts():
    """
    Бот-заглушка: у пользователя ЕСТЬ бусты (3 штуки).
    """
    bot = AsyncMock()

    member_mock = MagicMock()
    member_mock.status = "member"
    bot.get_chat_member = AsyncMock(return_value=member_mock)

    me_mock = MagicMock()
    me_mock.username = "testbot"
    bot.get_me = AsyncMock(return_value=me_mock)

    # 3 буста
    boost1, boost2, boost3 = MagicMock(), MagicMock(), MagicMock()
    boosts_mock = MagicMock()
    boosts_mock.boosts = [boost1, boost2, boost3]
    bot.get_user_chat_boosts = AsyncMock(return_value=boosts_mock)

    bot.export_chat_invite_link = AsyncMock(return_value="https://t.me/+testlink")

    bot.create_chat_invite_link = AsyncMock(return_value=MagicMock(invite_link="https://t.me/+testlink"))
    bot.__aenter__ = AsyncMock(return_value=bot)
    bot.__aexit__ = AsyncMock(return_value=None)

    return bot


# =====================================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ДЛЯ СОЗДАНИЯ ТЕСТОВЫХ ДАННЫХ
# =====================================================================

async def create_test_user(
    db: AsyncSession,
    telegram_id: int = 1001,
    username: str = "testuser",
    first_name: str = "Test User",
) -> User:
    user = User(
        telegram_id=telegram_id,
        first_name=first_name,
        username=username,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def create_test_channel(
    db: AsyncSession,
    owner_id: int,
    channel_id: int = 1,
) -> Channel:
    channel = Channel(
        id=channel_id,
        telegram_id=-1001234567890 - channel_id,
        owner_id=owner_id,
        title=f"Test Channel {channel_id}",
        username=f"testchannel{channel_id}",
        is_active=True,
        members_count=1000,
    )
    db.add(channel)
    await db.commit()
    await db.refresh(channel)
    return channel


async def create_test_template(
    db: AsyncSession,
    owner_id: int,
) -> PostTemplate:
    template = PostTemplate(
        owner_id=owner_id,
        text="Тестовый пост для розыгрыша",
        button_text="Участвовать",
        button_color="blue",
    )
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


async def create_test_giveaway(
    db: AsyncSession,
    creator_id: int,
    template_id: int,
    sponsor_channel_ids: list | None = None,
    winners_count: int = 1,
    use_boosts: bool = False,
    use_invites: bool = False,
    status: str = "active",
    use_captcha: bool = False,
) -> Giveaway:
    """
    Создаёт розыгрыш.
    sponsor_channel_ids хранится как JSON (в SQLite) или ARRAY (в PG).
    """
    giveaway = Giveaway(
        creator_id=creator_id,
        title="Тестовый розыгрыш",
        template_id=template_id,
        button_text="Участвовать",
        button_color_emoji="🎁",
        button_color="blue",
        mascot_id="1-duck",
        # Для SQLite передаём список — патч _ArrayAsJson сериализует его в JSON
        sponsor_channel_ids=sponsor_channel_ids or [],
        publish_channel_ids=[],
        result_channel_ids=[],
        boost_channel_ids=[],
        start_immediately=True,
        winners_count=winners_count,
        use_boosts=use_boosts,
        use_invites=use_invites,
        max_invites=100,
        use_captcha=use_captcha,
        status=status,
        is_active=(status == "active"),
    )
    db.add(giveaway)
    await db.commit()
    await db.refresh(giveaway)
    return giveaway


async def create_test_participant(
    db: AsyncSession,
    giveaway_id: int,
    user_id: int,
    invite_count: int = 0,
    has_boosted: bool = False,
    boost_count: int = 0,
    is_active: bool = True,
    is_winner: bool = False,
    ref_code: str | None = None,
) -> Participant:
    from models import generate_ref_code

    participant = Participant(
        giveaway_id=giveaway_id,
        user_id=user_id,
        referral_code=ref_code or generate_ref_code(),
        invite_count=invite_count,
        has_boosted=has_boosted,
        boost_count=boost_count,
        is_active=is_active,
        is_winner=is_winner,
    )
    db.add(participant)
    await db.commit()
    await db.refresh(participant)
    return participant


async def get_participant(
    db: AsyncSession,
    user_id: int,
    giveaway_id: int,
) -> Participant | None:
    from sqlalchemy import select
    result = await db.execute(
        select(Participant).where(
            Participant.user_id == user_id,
            Participant.giveaway_id == giveaway_id,
        )
    )
    return result.scalar_one_or_none()


async def get_winners(
    db: AsyncSession,
    giveaway_id: int,
) -> list[Participant]:
    from sqlalchemy import select
    result = await db.execute(
        select(Participant).where(
            Participant.giveaway_id == giveaway_id,
            Participant.is_winner == True,
        )
    )
    return list(result.scalars().all())