"""backend/models.py — MAX version

Портировано с Telegram-версии. Ключевые отличия MAX:
  • пользователь идентифицируется по user_id (был telegram_id)
  • канал/чат идентифицируется по chat_id (был telegram_id)
  • ID опубликованного сообщения — строка "mid" (в TG было int message_id)
  • нет кастом-эмодзи и цветных кнопок → эти поля убраны
  • бусты в MAX не поддерживаются: колонки оставлены для совместимости
    логики финализации, но во фронте не используются (use_boosts=False)
"""
from sqlalchemy import BigInteger, String, Boolean, DateTime, ForeignKey, Text, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY
from datetime import datetime, timezone
import secrets, string
from database import Base


class User(Base):
    __tablename__ = "users"
    # MAX user_id (был telegram_id)
    user_id:    Mapped[int]        = mapped_column(BigInteger, primary_key=True, index=True)
    username:   Mapped[str | None] = mapped_column(String(255))
    first_name: Mapped[str]        = mapped_column(String(255))
    created_at: Mapped[datetime]   = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    channels  = relationship("Channel",      back_populates="owner")
    templates = relationship("PostTemplate", back_populates="owner")
    giveaways = relationship("Giveaway",     back_populates="creator")


class Channel(Base):
    __tablename__ = "channels"
    id:            Mapped[int]        = mapped_column(primary_key=True, autoincrement=True)
    # MAX chat_id (был telegram_id)
    chat_id:       Mapped[int]        = mapped_column(BigInteger, unique=True, index=True)
    owner_id:      Mapped[int]        = mapped_column(BigInteger, ForeignKey("users.user_id"))
    title:         Mapped[str]        = mapped_column(String(255))
    username:      Mapped[str | None] = mapped_column(String(255))
    is_active:     Mapped[bool]       = mapped_column(Boolean, default=True)
    members_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # В MAX нет постоянных file_id как в TG; храним только публичный URL (после заливки в S3)
    photo_url:     Mapped[str | None] = mapped_column(String(500), nullable=True)
    owner = relationship("User", back_populates="channels")


class PostTemplate(Base):
    __tablename__ = "post_templates"
    id:          Mapped[int]        = mapped_column(primary_key=True, autoincrement=True)
    owner_id:    Mapped[int]        = mapped_column(BigInteger, ForeignKey("users.user_id"))
    text:        Mapped[str]        = mapped_column(Text)
    # В MAX медиа привязывается через token, полученный при загрузке (не постоянный file_id)
    media_token: Mapped[str | None] = mapped_column(String(500))
    media_type:  Mapped[str | None] = mapped_column(String(50))   # "image" | "video" | None
    button_text: Mapped[str]        = mapped_column(String(100), default="Участвовать")
    owner     = relationship("User",     back_populates="templates")
    giveaways = relationship("Giveaway", back_populates="template")


class Giveaway(Base):
    __tablename__ = "giveaways"

    id:         Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    creator_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id"))

    title:       Mapped[str] = mapped_column(String(255))
    template_id: Mapped[int] = mapped_column(ForeignKey("post_templates.id"))
    button_text: Mapped[str] = mapped_column(String(100), default="Участвовать")
    # Эмодзи в начале текста кнопки (обычный unicode; кастом-эмодзи в MAX нет)
    button_emoji: Mapped[str] = mapped_column(String(10), default="🎁")

    # Маскот розыгрыша (id файла без расширения: 1-duck, 2-cat, ...) — это фронтовая фича
    mascot_id: Mapped[str] = mapped_column(String(20), default="1-duck", server_default="1-duck")

    sponsor_channel_ids: Mapped[list[int]] = mapped_column(PG_ARRAY(BigInteger), default=list)
    publish_channel_ids: Mapped[list[int]] = mapped_column(PG_ARRAY(BigInteger), default=list)
    result_channel_ids:  Mapped[list[int]] = mapped_column(PG_ARRAY(BigInteger), default=list)
    # Бусты в MAX не поддерживаются — колонка для совместимости логики, во фронте off
    boost_channel_ids:   Mapped[list[int]] = mapped_column(
        PG_ARRAY(BigInteger), default=list, server_default="{}")

    start_immediately: Mapped[bool]            = mapped_column(Boolean, default=True)
    start_date:        Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_date:          Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    winners_count: Mapped[int]  = mapped_column(Integer, default=1)
    use_boosts:    Mapped[bool] = mapped_column(Boolean, default=False)   # MAX: всегда False
    use_invites:   Mapped[bool] = mapped_column(Boolean, default=False)
    max_invites:   Mapped[int]  = mapped_column(Integer, default=100)
    use_captcha:   Mapped[bool] = mapped_column(Boolean, default=False)

    is_active:  Mapped[bool] = mapped_column(Boolean, default=False)
    status:     Mapped[str]  = mapped_column(String(50), default="draft")
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Инфо о первом опубликованном посте (чтобы ответить на него результатами).
    # В MAX id сообщения — строка "mid", поэтому String, а не Integer.
    post_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    post_channel_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    creator  = relationship("User",         back_populates="giveaways")
    template = relationship("PostTemplate", back_populates="giveaways")


def generate_ref_code():
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(8))


class Participant(Base):
    __tablename__ = "participants"
    id:            Mapped[int]        = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    giveaway_id:   Mapped[int]        = mapped_column(Integer, ForeignKey("giveaways.id"), index=True)
    user_id:       Mapped[int]        = mapped_column(BigInteger, ForeignKey("users.user_id"), index=True)
    referral_code: Mapped[str]        = mapped_column(String(20), unique=True, index=True, default=generate_ref_code)
    referred_by:   Mapped[str | None] = mapped_column(String(20), nullable=True)
    invite_count:  Mapped[int]        = mapped_column(Integer, default=0)
    has_boosted:   Mapped[bool]       = mapped_column(Boolean, default=False)   # MAX: не используется
    boost_count:   Mapped[int]        = mapped_column(Integer, default=0)       # MAX: не используется
    is_winner:     Mapped[bool]       = mapped_column(Boolean, default=False)
    is_active:     Mapped[bool]       = mapped_column(Boolean, default=True)
    joined_at:     Mapped[datetime]   = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ChannelEvent(Base):
    __tablename__ = "channel_events"
    # ВНИМАНИЕ: MAX может не присылать события join/leave по каналу так же, как TG.
    # Таблицу оставляем для аналитики прироста; наполнять будем тем, что реально
    # приходит в вебхуках MAX (проверим на срезе с каналами).
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(20))   # "join" | "leave"
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))