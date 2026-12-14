"""Контролируемая деградация: отказ провайдера — режим, а не ошибка.

check(providers) → {"mode": ok|local_only|cloud_only|none, "live": {...}}
  живость — дешёвая проба /v1/models с таймаутом ~3с, кэш на ~20с;
notice_for(mode, track) → текст для клиента ('' — штатный маршрут);
NONE_NOTICE — текст для режима none, его импортирует оркестратор.
Крючок в app/orchestrator.py::_degrade_turn уже вызывает check: режим
none → тикет оператору через actions-MCP + аудит.
"""
from __future__ import annotations

import asyncio
import time

import httpx

NONE_NOTICE = (
    "Сейчас оба провайдера модели не отвечают. Я создал обращение оператору: "
    "он свяжется с вами и поможет с запросом. Ничего не потеряно."
)

# Ход упал не из-за провайдеров (пробы живы): честно не называем причину
# «оба провайдера недоступны» — см. orchestrator._degrade_turn.
TURN_FAILED_NOTICE = (
    "Ход не удалось обработать из-за внутренней ошибки. Я создал обращение "
    "оператору: он свяжется с вами и поможет с запросом. Ничего не потеряно."
)

CACHE_TTL_SEC = 20.0
PROBE_TIMEOUT_SEC = 3.0
_CACHE: dict[tuple[str, str], tuple[float, bool]] = {}


def _base_url(provider) -> str:
    client = getattr(provider, "client", None)
    raw = getattr(client, "base_url", "") if client is not None else ""
    return str(raw or "").rstrip("/")


def _probe(url: str) -> bool:
    if not url:
        return False
    try:
        with httpx.Client(trust_env=False, timeout=PROBE_TIMEOUT_SEC) as client:
            response = client.get(f"{url}/models")
        return response.status_code == 200
    except Exception:  # noqa: BLE001 — недоступность это результат пробы
        return False


def _is_live(provider) -> bool:
    url = _base_url(provider)
    key = (getattr(provider, "name", ""), url)
    now = time.monotonic()
    cached = _CACHE.get(key)
    if cached and now - cached[0] < CACHE_TTL_SEC:
        return cached[1]
    live = _probe(url)
    _CACHE[key] = (now, live)
    return live


def check(providers) -> dict:
    """Режим по живости провайдеров: ok / local_only / cloud_only / none."""
    providers = list(providers or [])
    live = {getattr(provider, "name", ""): _is_live(provider) for provider in providers}
    has_local = live.get("local", False)
    has_cloud = live.get("cloud", False)
    if has_local and has_cloud:
        mode = "ok"
    elif has_local:
        mode = "local_only"
    elif has_cloud:
        mode = "cloud_only"
    else:
        mode = "none"
    return {"mode": mode, "live": live}


async def check_async(providers) -> dict:
    """Async-вариант check(): синхронные HTTP-пробы — в threadpool, не в event loop."""
    return await asyncio.to_thread(check, providers)


def notice_for(mode: str, track: str = "") -> str:
    """Текст клиенту для режима; пустая строка — штатный маршрут."""
    if mode == "none":
        return NONE_NOTICE
    if mode == "local_only":
        if track == "complex":
            return (
                "Облачная модель сейчас не отвечает — сложный запрос обслуживает "
                "локальная модель в ограниченном режиме: часть онлайн-проверок не выполнена."
            )
        return ""
    if mode == "cloud_only":
        if track == "complex":
            return ""  # complex штатно обслуживает облако
        return "Локальная модель сейчас не отвечает — отвечает облачная модель."
    return ""
