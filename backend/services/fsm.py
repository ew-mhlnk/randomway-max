"""backend/services/fsm.py — состояние диалога с ботом (что бот сейчас ждёт от человека).

Хранится в Redis: fsm:<user_id> → {"state": "...", "data": {...}}, живёт сутки.
"""
import json
import logging

from api.dependencies import get_redis

TTL = 24 * 3600


async def get(user_id: int) -> tuple[str | None, dict]:
    try:
        raw = await (await get_redis()).get(f"fsm:{user_id}")
        if raw:
            obj = json.loads(raw)
            return obj.get("state"), obj.get("data") or {}
    except Exception as e:
        logging.warning(f"fsm.get({user_id}) failed: {e}")
    return None, {}


async def set(user_id: int, state: str, data: dict | None = None) -> None:
    await (await get_redis()).set(
        f"fsm:{user_id}", json.dumps({"state": state, "data": data or {}}), ex=TTL)


async def clear(user_id: int) -> None:
    try:
        await (await get_redis()).delete(f"fsm:{user_id}")
    except Exception as e:
        logging.warning(f"fsm.clear({user_id}) failed: {e}")
