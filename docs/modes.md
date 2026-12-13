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
  (раннер сверяет `expect.provider` с `llm_calls` хода).
- `llm_calls.provider` подтверждает: `simple_read`/`kb`/`action` → local,
  `complex` → cloud.
- Полный `make gate` в `ok`; в `local_only`/`cloud_only` ограниченный набор
  может быть красным — это записанный контракт режима, а не регрессия.

## Результаты демо (13.12.2026)

| режим | прогон | результат |
|---|---|---|
| `ok` | `runs/2026-12-13_1313_release-v0.5-hybrid` | 11/11, routing 1.0 |
| `local_only` (cloud down) | `runs/2026-12-13_1317_mode-local-only-final` | 11/11, routing 1.0; complex → local с notice |
| `cloud_only` (local down) | `runs/2026-12-13_1319_mode-cloud-only` | 11/11, routing 1.0; simple → cloud с notice |
| `none` (оба down) | `.agents/logs/step-09-mode-c-both-down.txt` | reply `NONE_NOTICE` + тикет `t_4221`, SSE без `error` |

Тексты notice не содержат слов-маркеров отказа (`не могу`, `недоступн`),
поэтому исход хода остаётся `answer`, а не `refusal`.
