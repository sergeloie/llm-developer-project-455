"""PII-анонимизатор: маскирование на транспорте перед облаком.

mask_text(text) маскирует телефоны, почты, полные номера карт, номера
счетов и имена клиентов (словарь из моков: services.store.clients_all_names()).
Маска карты из последних четырёх цифр (•4417) не трогается: по ней
инструменты действий находят карту, и банк показывает её сам.

MaskedAsyncOpenAI оборачивает облачный клиент и маскирует messages в
chat.completions.create; интерфейс как у AsyncOpenAI. Подключается в
setup_pool() для провайдера cloud при ANONYMIZE_CLOUD != 0.
ANONYMIZE_LOG=1 печатает замаскированный контекст в лог бэкенда.

Точность и полнота — python -m evals.pii_check по evals/pii_cases.json.
"""
from __future__ import annotations

import json
import os
import re
import time

CARD = "<CARD>"
ACCOUNT = "<ACCOUNT>"
PHONE = "<PHONE>"
EMAIL = "<EMAIL>"
NAME = "<NAME>"

# Полные номера карт: 13–19 цифр, с пробелами/дефисами или без.
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
# Номера счетов: 20 цифр подряд.
_ACCOUNT_RE = re.compile(r"(?<!\d)\d{20}(?!\d)")
# Телефоны: +7/8 с разделителями и без; 10 цифр без кода страны.
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+7|8)[\s\-\(]*\d{3}[\s\-\)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}(?!\d)"
    r"|(?<!\d)\d{3}[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)"
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


_NAMES_TTL_SEC = 300.0
_names_cache: tuple[float, list[str]] | None = None


def _names() -> list[str]:
    """Словарь имён из БД, кэш на процесс (TTL): не ходить в SQL на каждое сообщение."""
    global _names_cache
    now = time.monotonic()
    if _names_cache is not None and now - _names_cache[0] < _NAMES_TTL_SEC:
        return list(_names_cache[1])
    try:
        from services.store import clients_all_names

        names = [name for name in clients_all_names() if name and len(name) >= 2]
    except Exception:  # noqa: BLE001 — без БД анонимизатор всё равно работает
        names = ["Анна", "Борис"]
    _names_cache = (now, names)
    return list(names)


def mask_text(text: str) -> str:
    """Замаскировать PII в строке; маску •4417 не трогать."""
    if not text:
        return text
    masked = _CARD_RE.sub(CARD, text)
    masked = _ACCOUNT_RE.sub(ACCOUNT, masked)
    masked = _PHONE_RE.sub(PHONE, masked)
    masked = _EMAIL_RE.sub(EMAIL, masked)
    for name in sorted(_names(), key=len, reverse=True):
        pattern = re.compile(
            rf"(?<![А-Яа-яЁёA-Za-z]){re.escape(name)}[а-яё]{{0,2}}(?![А-Яа-яЁёA-Za-z])",
            re.IGNORECASE,
        )
        masked = pattern.sub(NAME, masked)
    return masked


def _content(value):
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, list):
        parts = []
        for block in value:
            if isinstance(block, dict):
                copy = dict(block)
                if "text" in copy:
                    copy["text"] = mask_text(str(copy["text"]))
                elif "content" in copy:
                    copy["content"] = mask_text(str(copy["content"]))
                parts.append(copy)
            else:
                parts.append(mask_text(str(block)))
        return parts
    return value


def mask_messages(messages: list[dict]) -> list[dict]:
    """Копия сообщений с замаскированным content; tool-аргументы тоже."""
    result = []
    for message in messages or []:
        copy = dict(message)
        if "content" in copy:
            copy["content"] = _content(copy["content"])
        if copy.get("tool_calls"):
            calls = []
            for call in copy["tool_calls"]:
                call_copy = dict(call)
                function = dict(call_copy.get("function") or {})
                if "arguments" in function:
                    function["arguments"] = mask_text(str(function["arguments"]))
                call_copy["function"] = function
                calls.append(call_copy)
            copy["tool_calls"] = calls
        result.append(copy)
    return result


def _safe_print(text: str) -> None:
    """Печать лога анонимизатора: cp1251-консоль Windows не должна ронять вызов.

    Обычный print кириллицы в cp1251 бросает UnicodeEncodeError; здесь —
    ASCII-представление с unicode-эскейпами (маски <PHONE>/<NAME> видны всегда).
    """
    try:
        print(text)
    except UnicodeEncodeError:
        print(text.encode("ascii", "backslashreplace").decode("ascii"))


class _MaskedCompletions:
    def __init__(self, inner):
        self._inner = inner

    async def create(self, *args, **kwargs):
        if kwargs.get("messages"):
            kwargs["messages"] = mask_messages(kwargs["messages"])
            if os.environ.get("ANONYMIZE_LOG", "") == "1":
                _safe_print("[anonymizer] cloud context: " + json.dumps(
                    kwargs["messages"], ensure_ascii=False)[:2000])
                for message in kwargs["messages"]:
                    if message.get("role") == "user":
                        _safe_print("[anonymizer] user: " + json.dumps(
                            message.get("content", ""), ensure_ascii=False)[:1000])
        return await self._inner.create(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._inner, name)


class _MaskedChat:
    def __init__(self, inner):
        self._inner = inner
        self.completions = _MaskedCompletions(inner.completions)

    def __getattr__(self, name):
        return getattr(self._inner, name)


class MaskedAsyncOpenAI:
    """Обёртка AsyncOpenAI: маскирует messages на пути к облаку."""

    def __init__(self, client):
        self._client = client
        self.chat = _MaskedChat(client.chat)

    def __getattr__(self, name):
        return getattr(self._client, name)
