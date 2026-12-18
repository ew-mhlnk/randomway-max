"""Перевод разметки сообщений MAX в html и сборка вложений поста."""
import json
from types import SimpleNamespace

from services.post_sender import (
    markup_to_html, extract_media, media_type_of, template_attachments)


def test_plain_text_is_escaped():
    assert markup_to_html("a < b & c", None) == "a &lt; b &amp; c"


def test_overlapping_styles_do_not_cross():
    html = markup_to_html("Привет мир", [
        {"type": "strong", "from": 0, "length": 6},
        {"type": "emphasized", "from": 3, "length": 7},
    ])
    assert html == "<b>При</b><i><b>вет</b></i><i> мир</i>"


def test_offsets_after_emoji_use_utf16():
    # 🎁 занимает 2 позиции в UTF-16: «мир» начинается с позиции 3
    html = markup_to_html("🎁 мир", [{"type": "strong", "from": 3, "length": 3}])
    assert html == "🎁 <b>мир</b>"


def test_link():
    html = markup_to_html("сайт тут", [{"type": "link", "from": 5, "length": 3, "url": "https://x.ru/?a=1&b=2"}])
    assert html == 'сайт <a href="https://x.ru/?a=1&b=2">тут</a>'


def test_media_and_keyboard():
    media = extract_media([
        {"type": "image", "payload": {"token": "t1", "url": "u"}},
        {"type": "sticker", "payload": {"code": "x"}},
        {"type": "video", "payload": {"token": "t2"}},
    ])
    assert media == [{"type": "image", "token": "t1"}, {"type": "video", "token": "t2"}]
    assert media_type_of(media) == "video"
    tpl = SimpleNamespace(media_id=json.dumps(media))
    kb = {"type": "inline_keyboard", "payload": {"buttons": []}}
    atts = template_attachments(tpl, kb)
    assert atts[0] == {"type": "image", "payload": {"token": "t1"}}
    assert atts[-1] is kb
