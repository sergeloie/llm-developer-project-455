"""Пул провайдеров модели: облако и локаль под одним контрактом.

    # .env: порядок пула и параметры каждого провайдера
    LLM_PROVIDER_ORDER=cloud,local
    LLM_CLOUD_BASE_URL=...   LLM_CLOUD_MODEL=...   LLM_CLOUD_API_KEY=...
    LLM_LOCAL_BASE_URL=...   LLM_LOCAL_MODEL=...   LLM_LOCAL_STACK=llama.cpp

Контракт (см. вызовы в app/llm.py, app/planner.py, app/main.py, tests/smoke.py):

  Provider(name, model, client) — cooldown_until, live(), cool_down(),
    describe() → {"name", "model"} для манифеста прогона батареи (evals/run_evals.py)
    ретраим только 429 / 5xx / таймаут / сетевую ошибку; 400/401/403 —
    ошибка вызова, провайдера не меняем; кулдаун LLM_FAILOVER_COOLDOWN_SEC.
  setup_pool() → список Provider по LLM_PROVIDER_ORDER из .env;
    провайдер без LLM_<ИМЯ>_* пропускается; пустой пул — SystemExit.
  resolve(trace_id, agent_id) → Provider: sticky по trace_id — ход
    живёт на одной модели; без решения — первый живой.
  run(agent, run_input, *, trace_id, agent_id) → (результат Runner, Provider):
    OpenAIChatCompletionsModel(model=…, openai_client=…) на копии агента
    (dataclasses.replace), 429/5xx → следующий провайдер.
  route_turn(trace_id, message) → track: классификатор трека (малые модели)
    приклеивает ход к провайдеру; при ROUTING_MODE=off не решает.
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from openai import AsyncOpenAI

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_COOLDOWN_SEC = 60.0


@dataclass
class Provider:
    name: str
    model: str
    client: Any
    cooldown_until: float = 0.0

    def live(self) -> bool:
        """Провайдер не в кулдауне после 429/5xx/таймаута."""
        return time.monotonic() >= self.cooldown_until

    def cool_down(self, seconds: float | None = None) -> None:
        if seconds is None:
            seconds = float(os.environ.get("LLM_FAILOVER_COOLDOWN_SEC", DEFAULT_COOLDOWN_SEC))
        self.cooldown_until = time.monotonic() + max(0.0, seconds)

    def describe(self) -> dict:
        return {"name": self.name, "model": self.model}


PROVIDERS: list[Provider] = []
TRACE_PROVIDERS: dict[str, str] = {}
TRACE_TRACKS: dict[str, str] = {}


def _client(base_url: str, api_key: str) -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=base_url.rstrip("/"),
        api_key=api_key or "none",
        http_client=httpx.AsyncClient(trust_env=False, timeout=180),
    )


def _cloud_client(base_url: str, api_key: str) -> AsyncOpenAI:
    """Облачный клиент; при ANONYMIZE_CLOUD != 0 — в обёртке-анонимизаторе."""
    client: Any = _client(base_url, api_key)
    if os.environ.get("ANONYMIZE_CLOUD", "1") == "0":
        return client
    try:
        from inference.anonymizer import MaskedAsyncOpenAI

        return MaskedAsyncOpenAI(client)
    except Exception as exc:  # noqa: BLE001 — fail-closed: ПДн голым клиентом не шлём
        raise RuntimeError(
            "ANONYMIZE_CLOUD включён, но маскирующий клиент не построен: "
            f"{exc!r}. Отказ старта — вместо тихого отправления контекста в "
            "облако без маскирования. Либо почините анонимизатор, либо явно "
            "задайте ANONYMIZE_CLOUD=0."
        ) from exc


def setup_pool() -> list[Provider]:
    """Собрать пул по LLM_PROVIDER_ORDER; пустой провайдер пропускается."""
    global PROVIDERS
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    order = [p.strip() for p in os.environ.get("LLM_PROVIDER_ORDER", "").split(",") if p.strip()]
    providers: list[Provider] = []
    for name in order:
        prefix = f"LLM_{name.upper()}_"
        base_url = os.environ.get(f"{prefix}BASE_URL", "").strip()
        model = os.environ.get(f"{prefix}MODEL", "").strip()
        if not base_url or not model:
            continue  # провайдер не настроен — пропускаем
        api_key = os.environ.get(f"{prefix}API_KEY", "") or "none"
        client = _cloud_client(base_url, api_key) if name == "cloud" else _client(base_url, api_key)
        providers.append(Provider(name=name, model=model, client=client))

    if not providers:
        raise SystemExit(
            "пул провайдеров пуст: задайте LLM_PROVIDER_ORDER и LLM_<ИМЯ>_BASE_URL/MODEL в .env"
        )
    PROVIDERS[:] = providers
    # модель по умолчанию для сборки агентов (app/main.py делает это же на старте)
    try:
        from core import config

        config.MODEL_NAME = providers[0].model
    except Exception:  # noqa: BLE001 — inference может использоваться без core.config
        pass
    return PROVIDERS


def enabled() -> bool:
    return bool(PROVIDERS)


def _by_name(name: str) -> Provider | None:
    return next((p for p in PROVIDERS if p.name == name), None)


def _first_live(exclude: set[str] | None = None) -> Provider | None:
    exclude = exclude or set()
    return next((p for p in PROVIDERS if p.name not in exclude and p.live()), None)


def resolve(trace_id: str, agent_id: str = "") -> Provider:
    """Sticky по trace_id: ход живёт на одной модели; иначе первый живой."""
    if not PROVIDERS:
        setup_pool()
    bound = TRACE_PROVIDERS.get(trace_id or "")
    if bound:
        provider = _by_name(bound)
        if provider is not None and provider.live():
            return provider
    provider = _first_live() or PROVIDERS[0]
    if trace_id:
        TRACE_PROVIDERS[trace_id] = provider.name
    return provider


def route_turn(trace_id: str, message: str) -> str:
    """Классифицировать трек хода и приклеить его к провайдеру (sync-обёртка).

    Основная реализация — async route_turn_for_turn; синхронная версия нужна
    только тем, кто не может ждать, и работает лишь в rule-режиме.
    """
    mode = (os.environ.get("ROUTING_MODE", "off") or "off").lower()
    if mode != "rule":
        return ""
    try:
        from inference import router

        track = router.classify(message)
    except Exception:  # noqa: BLE001 — routing не может уронить ход
        return ""
    _bind_track(trace_id, track)
    return track


def _bind_track(trace_id: str, track: str) -> None:
    if not trace_id or track not in ("simple_read", "kb", "action", "complex"):
        return
    TRACE_TRACKS[trace_id] = track
    preferred = "cloud" if track == "complex" else "local"
    provider = _by_name(preferred)
    if provider is not None and provider.live():
        TRACE_PROVIDERS[trace_id] = provider.name


async def route_turn_for_turn(trace_id: str, message: str) -> str:
    """Трек хода: rule-таблица или промпт-режим; приклеивает провайдера."""
    mode = (os.environ.get("ROUTING_MODE", "off") or "off").lower()
    if mode not in ("rule", "prompt"):
        return ""
    try:
        from inference import router

        track = (await router.classify_with_model(message, trace_id=trace_id)
                 if mode == "prompt" else router.classify(message))
    except Exception:  # noqa: BLE001 — routing не может уронить ход
        return ""
    _bind_track(trace_id, track)
    return track


def version_of(provider: Provider) -> str:
    """Версия модельного слоя для провайдера (выпуск: из versions.json).

    Подписываем вызов выпущенной версией только если провайдер И модель
    совпадают с выпуском: смена модели в .env без выпуска (silent-break)
    не должна подписываться текущей версией.
    """
    try:
        data = json.loads((ROOT / "versions.json").read_text(encoding="utf-8"))
        release = data.get("releases", {}).get(data.get("current", ""), {})
        expected = release.get("provider", {})
        if expected.get("name") == provider.name and (
            not expected.get("model") or expected["model"] == provider.model
        ):
            return data.get("current", "")
    except (OSError, ValueError):
        pass
    return ""


def _retryable(exc: BaseException) -> bool:
    """429 / 5xx / таймаут / сетевая ошибка — можно идти к следующему провайдеру."""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status == 429 or 500 <= status < 600
    try:
        from openai import APIConnectionError, APITimeoutError, RateLimitError

        if isinstance(exc, (APITimeoutError, APIConnectionError, RateLimitError)):
            return True
    except Exception:  # noqa: BLE001
        pass
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError, asyncio.TimeoutError)):
        return True
    # Some SDKs wrap the original HTTP error into a cause/context.
    cause = exc.__cause__ or exc.__context__
    if cause is not None and cause is not exc:
        return _retryable(cause)
    return False


def _model_for(provider: Provider):
    from agents import OpenAIChatCompletionsModel

    return OpenAIChatCompletionsModel(model=provider.model, openai_client=provider.client)


async def run(agent, run_input, *, trace_id: str = "", agent_id: str = "") -> tuple[Any, Provider]:
    """Вызов агента с failover: старт с sticky-провайдера, ретрай 429/5xx."""
    from agents import Runner

    if not PROVIDERS:
        setup_pool()
    start = resolve(trace_id, agent_id)
    ordered = [start] + [p for p in PROVIDERS if p is not start]
    last_exc: BaseException | None = None
    for provider in ordered:
        if not provider.live() and provider is not start:
            continue
        bound_agent = dataclasses.replace(agent, model=_model_for(provider))
        try:
            result = await Runner.run(bound_agent, run_input, max_turns=6)
        except Exception as exc:  # noqa: BLE001 — решаем, ретраить или нет
            last_exc = exc
            if not _retryable(exc):
                raise
            provider.cool_down()
            continue
        if trace_id:
            TRACE_PROVIDERS[trace_id] = provider.name
        return result, provider
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("нет живых провайдеров модели")
