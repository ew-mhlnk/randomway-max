"""backend/services/post_sender.py

Единое место, где шаблон поста превращается в вызов Bot API.

Обычный пост с медиа — это sendPhoto/sendVideo с подписью (лимит Telegram — 1024 символа).
Длинный пост с картинкой отправляем как обычный текст (до 4096), а картинку прикрепляем
большим превью ссылки над текстом — так пост остаётся одним сообщением.
"""
MAX_TEXT = 4096      # текст без медиа и длинный пост с картинкой
MAX_CAPTION = 1024   # подпись к фото / видео / GIF


def is_long_photo_post(template) -> bool:
    # media_url заполняется только когда текст длиннее лимита подписи (см. handlers/posts.py)
    return template.media_type == "photo" and bool(getattr(template, "media_url", None))


def template_send_params(template, chat_id: int) -> tuple[str, dict]:
    """(метод Bot API, параметры) для отправки шаблона в чат. Кнопки добавляет вызывающий."""
    params: dict = {"chat_id": chat_id, "parse_mode": "HTML"}
    text = template.text or ""

    if is_long_photo_post(template):
        params["text"] = text
        params["link_preview_options"] = {
            "url": template.media_url,
            "prefer_large_media": True,
            "show_above_text": True,
        }
        return "sendMessage", params

    if template.media_type == "photo":
        params["photo"], params["caption"] = template.media_id, text
        return "sendPhoto", params
    if template.media_type == "video":
        params["video"], params["caption"] = template.media_id, text
        return "sendVideo", params
    if template.media_type == "animation":
        params["animation"], params["caption"] = template.media_id, text
        return "sendAnimation", params

    params["text"] = text
    # В чисто текстовом посте случайная ссылка не должна разворачиваться в превью сама по себе —
    # оставляем поведение Telegram по умолчанию.
    return "sendMessage", params
