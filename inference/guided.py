"""Guided decoding: структурированный выход для локальной модели.

guided_chat(messages, schema) → dict:
  один вызов локального провайдера с response_format json_schema
  (llama-server, LM Studio, Ollama, vLLM поддерживают); 400 от сервера
  (стек не понял schema) → фолбэк «просто верни JSON» с parse-проверкой.
Конфиг — LLM_LOCAL_BASE_URL/MODEL/STACK; стек: явное значение или
авто-детект по порту (11434 → ollama, 1234 → lmstudio, 8000 → vllm,
прочее → llama.cpp).

Используется промпт-режимом router (схема {track}) и repair-планом
невалидного Plan (app/planner.py).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import httpx
from dotenv import load_dotenv
from openai import AsyncOpenAI

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

STACKS = ("llama.cpp", "lmstudio", "ollama", "vllm")


def _detect_stack(base_url: str) -> str:
    port = ""
    match = re.search(r":(\d+)", base_url or "")
    if match:
        port = match.group(1)
    return {
        "11434": "ollama",
        "1234": "lmstudio",
        "8000": "vllm",
    }.get(port, "llama.cpp")


def _client_config() -> tuple[str, str, str]:
    """(base_url, api_key, stack) из LLM_LOCAL_*; стек — явно или по порту."""
    base_url = (os.environ.get("LLM_LOCAL_BASE_URL", "") or "").rstrip("/")
    api_key = os.environ.get("LLM_LOCAL_API_KEY", "") or "none"
    stack = (os.environ.get("LLM_LOCAL_STACK", "") or "").strip()
    if not stack:
        stack = _detect_stack(base_url)
    return base_url, api_key, stack


def _loads(content: str) -> dict:
    """Снять ```json … ``` и разобрать JSON; невалидный ответ — ValueError."""
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text).strip()
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"ответ модели не JSON: {text[:120]!r}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"ожидался JSON-объект, получено: {type(data).__name__}")
    return data


def _client() -> AsyncOpenAI:
    base_url, api_key, _ = _client_config()
    return AsyncOpenAI(
        base_url=base_url,
        api_key=api_key,
        http_client=httpx.AsyncClient(trust_env=False, timeout=180),
    )


def _model() -> str:
    return os.environ.get("LLM_LOCAL_MODEL", "") or "local"


async def guided_chat(messages: list[dict], schema: dict) -> dict:
    """Один вызов локальной модели со схемой; фолбэк «просим JSON» на 400."""
    base_url, _, _ = _client_config()
    if not base_url:
        raise RuntimeError("LLM_LOCAL_BASE_URL не задан — guided_chat без провайдера")
    client = _client()
    model = _model()
    response_format = {
        "type": "json_schema",
        "json_schema": {"name": "response", "schema": schema, "strict": True},
    }
    try:
        r = await client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0.0,
            response_format=response_format,
        )
        return _loads(r.choices[0].message.content or "")
    except Exception as exc:  # noqa: BLE001 — 400/неизвестный стек: фолбэк
        status = getattr(exc, "status_code", None)
        if status != 400:
            raise
        hint = (
            "Верни только JSON-объект, который строго соответствует схеме ниже. "
            "Никакого текста, markdown и комментариев.\n"
            + json.dumps(schema, ensure_ascii=False)
        )
        r = await client.chat.completions.create(
            model=model,
            messages=[*messages, {"role": "system", "content": hint}],
            temperature=0.0,
        )
        return _loads(r.choices[0].message.content or "")
