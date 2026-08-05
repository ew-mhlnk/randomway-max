"""backend/config.py

Единая точка конфигурации. Все env читаются здесь, остальной код импортирует
`settings`, а не дёргает os.getenv по всему проекту (чистая архитектура).
"""
import hashlib
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # extra="ignore" — чтобы посторонние env-переменные (например NEXT_PUBLIC_*)
    # не роняли валидацию.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # ── MAX bot ────────────────────────────────────────────────
    max_bot_token: str
    webhook_url: str = "https://api.randomway.online"   # без хвостового /webhook
    webhook_secret: str = ""                            # если пусто — выведем из токена
    mini_app_url: str = "https://app.randomway.online"
    bot_username: str = ""

    # ── Инфраструктура ─────────────────────────────────────────
    database_url: str
    redis_url: str

    # ── S3 (Cloudflare R2) — понадобится в срезе с медиа/аватарками ──
    s3_endpoint_url: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket_name: str = ""
    s3_public_url: str = ""

    # ── Капча (Turnstile) — срез участия ───────────────────────
    turnstile_secret_key: str = ""

    # ── Dev-доступ к API (только для проверки curl'ом; в проде НЕ задавать) ──
    dev_api_token: str = ""

    # ── Админка ────────────────────────────────────────────────
    admin_username: str = "admin"
    admin_password: str = ""
    admin_secret_token: str = ""

    @property
    def webhook_path(self) -> str:
        return "/webhook"

    @property
    def full_webhook_url(self) -> str:
        return f"{self.webhook_url.rstrip('/')}{self.webhook_path}"

    @property
    def resolved_webhook_secret(self) -> str:
        """MAX требует secret 5–256 символов. Если не задан явно — выводим из токена."""
        if self.webhook_secret:
            return self.webhook_secret
        return hashlib.sha256(self.max_bot_token.encode()).hexdigest()[:32]


settings = Settings()  # type: ignore[call-arg]