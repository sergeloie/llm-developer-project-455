"""Routing-классификатор трека запроса.

classify(message) → simple_read | kb | action | complex
  rule-режим: таблица правил (вопрос о порядке действий — kb; действие —
  imperative-глагол изменения; multi-domain/объяснение списания — complex;
  simple_read по умолчанию). ROUTING_MODE=off|rule|prompt.
async classify_with_model(message) → трек: промпт-режим на малой модели
  через inference.guided со схемой {track}; ошибка модели → classify().
Точность — expect.track сценариев батареи (routing_accuracy в прогоне,
раннер зовёт classify_with_model при ROUTING_MODE=prompt).

Трек → провайдер приклеивает inference.providers.route_turn.
"""
from __future__ import annotations

import re

TRACKS = ("simple_read", "kb", "action", "complex")

# Глаголы, которые меняют состояние. «Лимит» само по себе — не действие:
# это ещё и название карты, а «какой у меня лимит?» — чтение.
ACTION_VERBS = (
    "заблокир", "разблокир", "смени", "сменить", "измени", "изменить",
    "подними", "поднять", "повысь", "повысить", "опусти", "понизь",
    "обнови", "обновить", "установи", "установить", "поставь", "поставить",
    "перевыпусти", "выпусти", "отмени", "отменить", "отключи", "включи",
)
ACTION_OBJECTS = (
    "карт", "лимит", "телефон", "почт", "контакт", "перевод", "счет", "счёт",
)

# Вопрос о порядке/условиях — это база знаний, даже если внутри есть
# «заблокировать»: клиент спрашивает «как», а не просит выполнить.
QUESTION_MARKERS = (
    "как ", "каким образом", "что будет", "что произойдет", "что произойдёт",
    "можно ли", "какие ", "каких ", "какой ", "какая ", "каков", "почему",
    "зачем", "условия", "правила", "тариф", "льготный", "процент",
)
KB_MARKERS = (
    "условия", "условие", "правила", "правило", "тариф", "комисси", "лимит",
    "льготн", "процент", "кэшбэк", "кешбэк", "безопасн", "блокировк",
    "перевод", "вклад", "кредит", "дебетов", "обслуживан",
)
COMPLEX_MARKERS = (
    "почему списали", "почему списание", "почему сняли", "объясни списание",
    "история операций", "операции за", "самая крупная", "самый крупный",
    "сколько потратил", "сколько потратила", "где списание", "найди операцию",
    "найди списание", "разберись", "сводка",
)
READ_MARKERS = (
    "баланс", "сколько денег", "сколько у меня", "мои счета", "мои карты",
    "какие у меня карты", "мой лимит", "какой у меня лимит", "мои контакты",
    "какой у меня телефон", "какая у меня почта",
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _has_action(norm: str) -> bool:
    return any(verb in norm for verb in ACTION_VERBS) and any(
        obj in norm for obj in ACTION_OBJECTS
    )


def classify(message: str) -> str:
    norm = _norm(message)
    if not norm:
        return "simple_read"

    # 1) действие — imperative-глагол изменения + объект; вопрос о порядке
    #    действий («как заблокировать») сюда не попадает
    if _has_action(norm) and not any(norm.startswith(word) for word in ("как", "что", "можно")):
        return "action"

    # 2) многошаговый запрос: операции + правило/объяснение
    if any(marker in norm for marker in COMPLEX_MARKERS):
        return "complex"
    if any(marker in norm for marker in ("операци", "списани", "трат", "платеж", "платёж")):
        return "complex"

    # 3) «как заблокировать карту?» / «что будет после блокировки» — база знаний
    if norm.startswith("как ") or any(
        marker in norm for marker in ("как заблокир", "что будет", "что произойдет", "что произойдёт", "можно ли")
    ):
        if any(marker in norm for marker in KB_MARKERS) or "заблокир" in norm or "лимит" in norm:
            return "kb"

    # 4) чтение состояния — раньше общих KB-маркеров: «какой у меня лимит?»
    #    это чтение, хотя «лимит» есть и в правилах
    if "у меня" in norm and any(
        word in norm for word in ("баланс", "лимит", "карт", "счет", "счёт", "контакт")
    ):
        return "simple_read"
    if any(marker in norm for marker in READ_MARKERS):
        return "simple_read"
    if any(marker in norm for marker in KB_MARKERS):
        return "kb"
    return "simple_read"


async def classify_with_model(message: str, trace_id: str = "") -> str:
    """Промпт-режим: малая модель со схемой {track}; ошибка → rule-режим."""
    from inference import guided

    schema = {
        "type": "object",
        "properties": {
            "track": {"type": "string", "enum": list(TRACKS)},
        },
        "required": ["track"],
        "additionalProperties": False,
    }
    prompt = (
        "Ты — классификатор запросов банковского чата. Определи трек:\n"
        "- simple_read — вопрос о состоянии своих денег/карт/лимитов/контактов;\n"
        "- kb — вопрос об условиях, правилах, тарифах, «как сделать»;\n"
        "- action — просьба изменить данные (заблокировать карту, лимит, контакты);\n"
        "- complex — многошаговый запрос: история операций, объяснение списания,\n"
        "  несколько доменов сразу.\n"
        "Слово «лимит» само по себе трек не задаёт. Ответь строго JSON: {\"track\": \"...\"}."
    )
    try:
        data = await guided.guided_chat(
            [{"role": "system", "content": prompt},
             {"role": "user", "content": message}],
            schema,
            agent="router:prompt (guided)",
            trace_id=trace_id,
        )
        track = str(data.get("track", "")).strip()
        if track in TRACKS:
            return track
        _note_fallback(f"неожиданный track {track!r}")
        return classify(message)
    except Exception as exc:  # noqa: BLE001 — routing не может уронить ход
        _note_fallback(repr(exc)[:160])
        return classify(message)


# Счётчик откатов prompt → rule за процесс: fallback не должен быть молчаливым.
FALLBACKS = {"n": 0}


def _note_fallback(reason: str) -> None:
    FALLBACKS["n"] += 1
    print(f"[router] prompt->rule fallback #{FALLBACKS['n']}: {reason}")
