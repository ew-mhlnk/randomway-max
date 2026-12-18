"""backend/services/max_api.py — тонкий клиент MAX Bot API (platform-api2.max.ru).

Без сторонних обёрток: все вызовы идут через request(), который
  • ставит заголовок Authorization: <токен>,
  • ждёт и повторяет при 429 / 5xx,
  • бросает MaxApiError с кодом и текстом ошибки MAX.

Кнопки «Открыть приложение» (open_app) отправляются как есть. Если MAX их не принял
(например, у бота ещё не подключено мини-приложение), клиент сам один раз повторяет
запрос, заменив их на обычные ссылки https://max.ru/<бот>?startapp=..., и дальше в этом
процессе сразу шлёт ссылки — пост или счётчик не теряются.
"""
import os
import json
import asyncio
import logging

import aiohttp

API_BASE = os.getenv("MAX_API_URL", "https://platform-api2.max.ru").rstrip("/")
ATTACHMENT_NOT_READY = "attachment.not.ready"


class MaxApiError(Exception):
    def __init__(self, status: int, code: str = "", message: str = ""):
        self.status, self.code, self.message = status, code or "", message or ""
        super().__init__(f"MAX API {status} {self.code}: {self.message}")

    @property
    def text(self) -> str:
        return f"{self.code} {self.message}".lower()


class MaxBot:
    # Общие на процесс: имя и id бота, и признак «open_app не работает — шлём ссылки»
    _me: dict | None = None
    _open_app_broken = False

    def __init__(self, token: str | None = None):
        self.token = token or os.getenv("BOT_TOKEN", "")

    # `async with MaxBot() as bot:` — для совместимости с кодом задач Celery
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    # ── Базовый вызов ────────────────────────────────────────────────────────
    async def request(self, method: str, path: str, *, params: dict | None = None,
                      body: dict | None = None, timeout: float = 20, retries: int = 3) -> dict:
        url = f"{API_BASE}{path}"
        q = {k: v for k, v in (params or {}).items() if v is not None}
        for attempt in range(retries):
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
                    async with s.request(method, url, params=q, json=body,
                                         headers={"Authorization": self.token}) as resp:
                        raw = await resp.text()
                        status = resp.status
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                if attempt + 1 < retries:
                    await asyncio.sleep(1 + attempt)
                    continue
                raise MaxApiError(0, "network", str(e)) from e

            try:
                data = json.loads(raw) if raw else {}
            except ValueError:
                data = {"message": raw[:300]}

            if status == 429 or status >= 500:
                if attempt + 1 < retries:
                    await asyncio.sleep(2 + attempt * 2)
                    continue
            if status >= 400:
                raise MaxApiError(status, data.get("code", ""), data.get("message", ""))
            # Некоторые методы отвечают 200 с success=false
            if isinstance(data, dict) and data.get("success") is False:
                raise MaxApiError(status, data.get("code", ""), data.get("message", ""))
            return data if isinstance(data, dict) else {"result": data}
        raise MaxApiError(429, "too.many.requests", "rate limit")

    # ── Бот ──────────────────────────────────────────────────────────────────
    async def get_me(self) -> dict:
        if MaxBot._me is None:
            MaxBot._me = await self.request("GET", "/me")
        return MaxBot._me

    async def set_commands(self, commands: list[tuple[str, str]]) -> None:
        await self.request("PATCH", "/me", body={
            "commands": [{"name": n, "description": d} for n, d in commands]})

    async def subscribe(self, url: str, update_types: list[str], secret: str) -> None:
        await self.request("POST", "/subscriptions", body={
            "url": url, "update_types": update_types, "secret": secret})

    async def get_subscriptions(self) -> list[dict]:
        return (await self.request("GET", "/subscriptions")).get("subscriptions") or []

    async def unsubscribe(self, url: str) -> None:
        await self.request("DELETE", "/subscriptions", params={"url": url})

    # ── Сообщения ────────────────────────────────────────────────────────────
    @staticmethod
    def _links_instead_of_app(attachments: list | None, username: str) -> list | None:
        if not attachments:
            return attachments
        out = []
        for att in attachments:
            if att.get("type") != "inline_keyboard":
                out.append(att)
                continue
            rows = []
            for row in att["payload"]["buttons"]:
                new_row = []
                for b in row:
                    if b.get("type") == "open_app":
                        start = b.get("payload") or ""
                        link = f"https://max.ru/{username}" + (f"?startapp={start}" if start else "?startapp")
                        new_row.append({"type": "link", "text": b["text"], "url": link})
                    else:
                        new_row.append(b)
                rows.append(new_row)
            out.append({"type": "inline_keyboard", "payload": {"buttons": rows}})
        return out

    @staticmethod
    def _has_app_button(attachments: list | None) -> bool:
        return any(b.get("type") == "open_app"
                   for att in (attachments or []) if att.get("type") == "inline_keyboard"
                   for row in att["payload"]["buttons"] for b in row)

    async def _with_app_fallback(self, call, attachments):
        if MaxBot._open_app_broken and self._has_app_button(attachments):
            attachments = self._links_instead_of_app(attachments, (await self.get_me()).get("username", ""))
        try:
            return await call(attachments)
        except MaxApiError as e:
            if e.status == 400 and self._has_app_button(attachments) and not MaxBot._open_app_broken:
                me = await self.get_me()
                try:
                    result = await call(self._links_instead_of_app(attachments, me.get("username", "")))
                except MaxApiError:
                    raise e from None          # дело не в кнопке — отдаём исходную ошибку
                # Со ссылками прошло — значит, MAX не принимает open_app; дальше сразу шлём ссылки
                logging.warning(f"MAX отклонил кнопку open_app ({e}); дальше отправляем обычные ссылки")
                MaxBot._open_app_broken = True
                return result
            raise

    async def send_message(self, *, chat_id: int | None = None, user_id: int | None = None,
                           text: str | None = None, attachments: list | None = None,
                           fmt: str | None = "html", notify: bool = True,
                           disable_link_preview: bool = False, reply_to: str | None = None) -> dict:
        """Возвращает объект Message (в нём body.mid — id сообщения)."""
        params = {"chat_id": chat_id, "user_id": user_id}
        if disable_link_preview:
            params["disable_link_preview"] = "true"

        async def call(atts):
            body: dict = {"notify": notify}
            if text is not None:
                body["text"] = text
            if atts:
                body["attachments"] = atts
            if fmt:
                body["format"] = fmt
            if reply_to:
                body["link"] = {"type": "reply", "mid": reply_to}
            # Только что загруженное вложение может быть «ещё не готово» — ждём и повторяем
            for i in range(6):
                try:
                    return (await self.request("POST", "/messages", params=params, body=body)).get("message") or {}
                except MaxApiError as e:
                    if ATTACHMENT_NOT_READY in e.text and i < 5:
                        await asyncio.sleep(1 + i)
                        continue
                    raise
            return {}

        return await self._with_app_fallback(call, attachments)

    async def edit_message(self, mid: str, *, text: str | None, attachments: list | None,
                           fmt: str | None = "html") -> None:
        """Правка сообщения. ВНИМАНИЕ: attachments заменяют все вложения целиком
        (картинки поста нужно передавать снова вместе с клавиатурой)."""
        async def call(atts):
            body: dict = {"attachments": atts if atts is not None else []}
            if text is not None:
                body["text"] = text
            if fmt:
                body["format"] = fmt
            return await self.request("PUT", "/messages", params={"message_id": mid}, body=body)

        await self._with_app_fallback(call, attachments)

    async def delete_message(self, mid: str) -> None:
        await self.request("DELETE", "/messages", params={"message_id": mid})

    async def answer_callback(self, callback_id: str, notification: str | None = None) -> None:
        body = {"notification": notification} if notification else {}
        try:
            await self.request("POST", "/answers", params={"callback_id": callback_id}, body=body, retries=1)
        except MaxApiError as e:
            logging.warning(f"answer_callback failed: {e}")

    # ── Чаты ─────────────────────────────────────────────────────────────────
    async def get_chat(self, chat_id: int) -> dict:
        return await self.request("GET", f"/chats/{chat_id}")

    async def get_members(self, chat_id: int, user_ids: list[int]) -> list[dict]:
        data = await self.request("GET", f"/chats/{chat_id}/members",
                                  params={"user_ids": ",".join(str(u) for u in user_ids)}, retries=2)
        return data.get("members") or []

    async def get_my_membership(self, chat_id: int) -> dict:
        return await self.request("GET", f"/chats/{chat_id}/members/me")

    # ── Файлы ────────────────────────────────────────────────────────────────
    async def upload(self, content: bytes, filename: str, kind: str = "file") -> dict:
        """Загружает файл и возвращает payload для вложения ({"token": ...})."""
        info = await self.request("POST", "/uploads", params={"type": kind})
        upload_url = info.get("url")
        if not upload_url:
            raise MaxApiError(0, "upload", "no upload url")
        form = aiohttp.FormData()
        form.add_field("data", content, filename=filename)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
            async with s.post(upload_url, data=form, headers={"Authorization": self.token}) as resp:
                raw = await resp.text()
                if resp.status >= 400:
                    raise MaxApiError(resp.status, "upload", raw[:300])
        try:
            uploaded = json.loads(raw) if raw else {}
        except ValueError:
            uploaded = {}
        if uploaded.get("token"):
            return {"token": uploaded["token"]}
        if info.get("token"):              # видео/аудио: токен выдаётся на первом шаге
            return {"token": info["token"]}
        if uploaded.get("photos"):         # картинки
            return {"photos": uploaded["photos"]}
        raise MaxApiError(0, "upload", f"unexpected upload answer: {raw[:200]}")


# ── Помощники для клавиатур ─────────────────────────────────────────────────
def keyboard(rows: list[list[dict]]) -> dict:
    return {"type": "inline_keyboard", "payload": {"buttons": rows}}


def callback_button(text: str, payload: str) -> dict:
    return {"type": "callback", "text": text, "payload": payload}


def link_button(text: str, url: str) -> dict:
    return {"type": "link", "text": text, "url": url}


async def app_button(bot: MaxBot, text: str, start_param: str | None = None) -> dict:
    """Кнопка, открывающая мини-приложение бота (по желанию — с параметром запуска)."""
    me = await bot.get_me()
    btn = {"type": "open_app", "text": text, "web_app": me.get("username") or "",
           "contact_id": me.get("user_id")}
    if start_param:
        btn["payload"] = start_param
    return btn
