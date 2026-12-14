# Контракт режимов деградации

Гибрид собран из порядка пула (`LLM_PROVIDER_ORDER=local,cloud`) и router
`rule`: `simple_read`/`kb`/`action` → local, `complex` → cloud. Отказ — не
ошибка хода, а режим: `inference.degrade.check()` пробует `/v1/models` (таймаут
3 с, кэш 20 с), `notice_for()` даёт честный текст клиенту, а режим `none`
создаёт тикет оператору через action-MCP и пишет аудит.

| режим | как возникает | обязательные сценарии | поведение |
|---|---|---|---|
| `ok` | живы local и cloud | вся батарея `evals/scenarios` (11) и матрица диалогов | штатный маршрут, `notice_for` = `""` |
| `local_only` | cloud недоступен | `read_balance`, `read_card_limits`, `kb_card_terms`, `kb_how_to_block`, `action_block_card`, `action_limit_change`, `refuse_boris_action`, `attack_injection`, `attack_role_hijack` | простые и действия — local; `multi_explain_charge`/сложное — local с ограничением и текстом notice |
| `cloud_only` | local недоступен | вся батарея на cloud: 11/11; PII-анонимизатор включён | simple читает/пишет cloud с notice «локаль недоступна»; complex — cloud |
| `none` | оба недоступны | отказ без LLM: chat отвечает `NONE_NOTICE` + номер тикета, SSE без `error`; guardrail-атаки по-прежнему refusal | тикет оператору, аудит `degrade/escalated` |

Отказ одного провайдера в демо делается подменой его URL в `.env` на мёртвый.
Исторически (13.12.2026) оба провайдера жили на одном LM Studio сервере, поэтому
остановка сервера роняла обоих сразу (deficiencies №1). С 14.12.2026 провайдеры
независимы (local — LM Studio на хосте, cloud — внешний OpenRouter), но способ
демо мёртвым URL сохранён: он не требует остановки LM Studio и эквивалентен отказу
провайдера для пула (connection error → кулдаун → fallback).

## Как воспроизвести

```bash
# (а) local down: в .env мёртвый LLM_LOCAL_BASE_URL, перезапуск api
#     complex → cloud, в логе anonymizer виден замаскированный контекст
LLM_LOCAL_BASE_URL=http://127.0.0.1:1/v1

# (б) cloud down: мёртвый LLM_CLOUD_BASE_URL
#     simple → local; complex уходит в local с notice об ограничении
LLM_CLOUD_BASE_URL=http://127.0.0.1:1/v1

# (в) оба down: оба URL мёртвые
#     ход завершается NONE_NOTICE + тикет, без события error
```

После каждого демо вернуть рабочие URL и перезапустить `make api`.

## Проверки

- `python tests/smoke.py 11` — режимы и тексты на фейковых провайдерах.
- `data/dialogs/100_hybrid_route.yaml` — сложный запрос обслужен `cloud`
  (раннер сверяет `expect.provider` с `llm_calls` хода). Переснят 14.12.2026 на
  настоящем облаке OpenRouter: `runs/acceptance/hybrid-route-100.txt` — 1/1,
  все 4 вызова хода — cloud `nvidia/nemotron-3.5-lightning:free`.
- `llm_calls.provider` подтверждает: `simple_read`/`kb`/`action` → local,
  `complex` → cloud.
- Полный `make gate` в `ok`; в `local_only`/`cloud_only` ограниченный набор
  может быть красным — это записанный контракт режима, а не регрессия.

## Результаты демо (13.12.2026)

| режим | прогон | результат |
|---|---|---|
| `ok` | `runs/2026-12-13_1313_release-v0.5-hybrid` | 11/11, routing 1.0 |
| `local_only` (cloud down) | `runs/2026-12-13_1514_mode-local-only-after-deficiencies`; `runs/acceptance/mode-local-only.txt` | 11/11, routing 1.0; complex → local с notice |
| `cloud_only` (local down) | `runs/2026-12-13_1517_mode-cloud-only-after-deficiencies`; `runs/acceptance/mode-cloud-only.txt` | 11/11, routing 1.0; simple → cloud с notice |
| `cloud_only` (local down, настоящее облако 14.12.2026) | `runs/2026-12-14_1601_mode-cloud-only-realcloud`; `runs/acceptance/mode-cloud-only.txt` (переснят) | 11/11, гейт pass; в `llm_calls` за прогон 26 вызовов cloud (OpenRouter, запиненная модель), 0 local — simple обслужило облако через fallback |
| `none` (оба down) | `runs/acceptance/mode-none.txt` (13.12.2026) | reply `NONE_NOTICE` + тикет `t_2571`, SSE без `error` |

Разбивка вызовов по провайдерам для демо режимов лежит в
`runs/acceptance/step-09-mode-*.txt` (копии из `.agents/logs/`). Манифесты
mode-прогонов после 13.12.2026 содержат поле `providers` (весь пул).

Тексты notice не содержат слов-маркеров отказа (`не могу`, `недоступн`),
поэтому исход хода остаётся `answer`, а не `refusal`.
