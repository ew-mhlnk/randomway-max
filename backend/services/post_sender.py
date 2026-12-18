"""backend/services/post_sender.py

Пост розыгрыша в MAX: текст в html + вложения (картинки/видео) + клавиатура —
всё одним сообщением, без лимита «подписи», как в Telegram.

Формат хранения в PostTemplate:
  text       — html (b, i, u, s, code, a), получен из разметки сообщения MAX
  media_id   — JSON-список вложений [{"type": "image"|"video", "token": "..."}]
  media_type — "photo" (только картинки) / "video" (есть видео) / None
"""
import os
import json

MAX_TEXT = 4000          # лимит текста сообщения в MAX
MAX_ATTACHMENTS = 10

# Разметка MAX → теги html, которые MAX умеет принимать
_TAGS = {
    "strong": "b", "emphasized": "i", "monospaced": "code", "strikethrough": "s",
    "underline": "u", "heading": "b",
}
# Как MAX считает from/length: в UTF-16 (как Telegram) или в символах Unicode.
# Переключается переменной окружения, если выяснится, что разметка «съезжает» после эмодзи.
_UNITS = os.getenv("MAX_MARKUP_UNITS", "utf16").lower()


def _units_to_index(text: str) -> list[int]:
    """Таблица: позиция в единицах MAX → индекс в строке Python."""
    if _UNITS != "utf16":
        return list(range(len(text) + 1))
    table = []
    for i, ch in enumerate(text):
        table.append(i)
        if ord(ch) > 0xFFFF:
            table.append(i)          # вторая половина суррогатной пары
    table.append(len(text))
    return table


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def markup_to_html(text: str, markup: list | None) -> str:
    """Текст + разметка из сообщения MAX → html. Теги никогда не пересекаются:
    текст режется на куски по всем границам, и каждый кусок оборачивается заново."""
    text = text or ""
    if not markup:
        return _esc(text)
    table = _units_to_index(text)

    def idx(u: int) -> int:
        u = max(0, min(u, len(table) - 1))
        return table[u]

    spans = []
    for m in markup:
        kind = m.get("type")
        if kind not in _TAGS and kind != "link":
            continue
        start = idx(int(m.get("from", 0)))
        end = idx(int(m.get("from", 0)) + int(m.get("length", 0)))
        if end > start:
            spans.append((start, end, kind, m.get("url")))
    if not spans:
        return _esc(text)

    cuts = sorted({0, len(text), *[s for s, _, _, _ in spans], *[e for _, e, _, _ in spans]})
    out = []
    for a, b in zip(cuts, cuts[1:]):
        piece = _esc(text[a:b])
        active = [sp for sp in spans if sp[0] <= a and sp[1] >= b]
        url = next((sp[3] for sp in active if sp[2] == "link" and sp[3]), None)
        tags = sorted({_TAGS[sp[2]] for sp in active if sp[2] in _TAGS})
        for t in tags:
            piece = f"<{t}>{piece}</{t}>"
        if url:
            safe = url.replace('"', "%22")
            piece = f'<a href="{safe}">{piece}</a>'
        out.append(piece)
    return "".join(out)


def extract_media(attachments: list | None) -> list[dict]:
    """Картинки и видео из входящего сообщения — токены можно отправлять повторно."""
    media = []
    for att in attachments or []:
        kind = att.get("type")
        token = (att.get("payload") or {}).get("token")
        if kind in ("image", "video") and token:
            media.append({"type": kind, "token": token})
    return media[:MAX_ATTACHMENTS]


def media_type_of(media: list[dict]) -> str | None:
    if not media:
        return None
    return "video" if any(m["type"] == "video" for m in media) else "photo"


def template_media(template) -> list[dict]:
    raw = getattr(template, "media_id", None)
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return [m for m in data if isinstance(m, dict) and m.get("token")]
    except (ValueError, TypeError):
        return []


def template_attachments(template, keyboard: dict | None = None) -> list[dict]:
    atts = [{"type": m["type"], "payload": {"token": m["token"]}} for m in template_media(template)]
    if keyboard:
        atts.append(keyboard)
    return atts


async def send_template(bot, template, *, chat_id: int | None = None, user_id: int | None = None,
                        keyboard: dict | None = None) -> dict:
    """Отправляет пост-шаблон. Возвращает объект Message."""
    return await bot.send_message(
        chat_id=chat_id, user_id=user_id, text=template.text or None,
        attachments=template_attachments(template, keyboard), fmt="html")
