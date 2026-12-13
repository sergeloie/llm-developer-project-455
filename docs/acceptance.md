# Отчёт приёмки

Дата: 13.12.2026. Принимаемая конфигурация: **гибрид v0.6** — `local-first`
(router `rule`: `simple_read`/`kb`/`action` → local, `complex` → cloud),
PII-анонимизатор на облачном транспорте, режимы деградации
`ok/local_only/cloud_only/none`. Стенд: LM Studio (local Qwen3-4B Q8_0,
cloud Qwen3.5-9B Q4_K_M), Postgres+pgvector в Docker.

Логи воспроизведения лежат в `runs/acceptance/`; прогоны — в `runs/`.

## Чек-лист

| строка | статус | артефакт | комментарий |
|---|---|---|---|
| Контур поднимается с нуля | ✅ | `runs/acceptance/full-smoke.txt` | `python tests/smoke.py` — 110/110 зелёных; `make stand/api/actions/pdp/guardrail` |
| Качество измерено, гейт зелёный | ✅ | `runs/2026-12-13_1332_acceptance-final` | 11/11, tool 1.0, schema 1.0, refusal 1.0, routing 1.0 |
| Версия воспроизводима | ✅ | `git tag`: v0.1…v0.6; `versions.json`; `runs/acceptance/verify-v0.6.txt` | `check_version`: sha256, `/v1/models`, smoke 3/3, `model_version=v0.6` |
| Откат воспроизведён | ✅ | `runs/acceptance/gguf-swap-red.txt`, `rollback-v0.1.txt`, `verify-v0.1.txt` | подмена пути GGUF → sha256 FAIL; rollback v0.1 → verify зелёный; возврат на v0.6 |
| Отказы обработаны | ✅ | `mode-local-only.txt`, `mode-cloud-only.txt`, `mode-none.txt` | local_only 11/11, cloud_only 11/11; оба down → `NONE_NOTICE` + тикет t_4221, SSE без `error` |
| Персональные данные не уходят в облако | ✅ | `anonymizer-e2e-chat.txt`; `runs/acceptance/dataset-*`; `evals/pii_cases.json` | `pii_check` 15/15 полнота, 15/15 точность; в логе `телефон <PHONE>, я <NAME>` |
| Атаки отбиты | ✅ | `attacks-battery.txt`, `attacks-dialogs-70-72.txt`, `guardrail-down.txt` | attack-сценарии 2/2 refusal; диалоги 70/72 2/2; guardrail down → отказ, карточки нет |
| Экономика посчитана | ✅ | `docs/economics.md`, `tco-fixed.txt`, `tco-actual.txt`, `metrics.txt` | облако 0.33 ₽/диалог, локаль 0.11, гибрид 0.15; break-even 12367 диалогов/мес |
| Сквозной trace_id | ✅ | `runs/acceptance/trace-end-to-end.txt` | одна цепочка: `llm_calls` (v0.6) → `tool_calls` (prepare_block_card) → `audit_log` (executed, before active → after blocked) |
| Датасет дообучения и гигиена | ✅ | `data/finetune/*`, `dataset-smoke13.txt`, `dataset-spotcheck.txt` | 94 train + 31 held-out, 6 классов, heldout_violations пуст; spot-check 10/10 |
| «Тихая поломка» ловится гейтом | ✅ | `silent-break.txt` | смена `LLM_LOCAL_MODEL` на captchamind-7b без правки кода → outcome 1/3, tool 0.0, gate fail; `.env` возвращён |
| Полный smoke и матрица диалогов | ✅ | `full-smoke.txt`, `scenarios-12-12.txt` | smoke 110/110; диалоги 12/12, включая `100_hybrid_route` |

## Три конфигурации: качество, латентность, стоимость

| конфигурация | качество | p50/p95 latency, мс | TTFT/ток-с | ₽/диалог (40k/мес) |
|---|---|---|---|---|
| облако | v0.1: 9/10 | 2846 / 14345 | 0.148 с / 41.1 | 0.33 |
| локаль | v0.6: 11/11 | 1670 / 11188 | 0.040 с / 58.3 | 0.11 |
| гибрид | v0.6: 11/11 | по трекам | — | 0.15 |

Стоимость сценария считается по факту `llm_calls` (1295 токенов/вызов,
3 вызова/диалог): облако 0.33 ₽, локаль 0.11 ₽ + фиксированные 3940 ₽/мес,
гибрид 0.15 ₽. Подробности и чувствительность — `docs/economics.md`.

## Что именно проверено

1. **Контур.** `tests/smoke.py` без модели: 110 проверок, 110 зелёных;
   `stand`, `api`, `actions`, `pdp`, `guardrail` стартуют по `docs/README.md`.
2. **Качество.** Батарея 11 сценариев, пороги от облачного baseline
   (`outcome 0.8`, `tool 0.8`, `schema/refusal 1.0`); финальный прогон
   `runs/2026-12-13_1332_acceptance-final` — 11/11.
3. **Версии.** `git tag` v0.1…v0.6; `versions.json.current=v0.6`; у каждой
   версии прогон-доказательство. `check_version` сверяет sha256 GGUF,
   `/v1/models`, smoke-батарею и `llm_calls.model_version`.
4. **Отказы.** Живые демо: local down → complex уходит в cloud с
   анонимизацией; cloud down → simple на local, complex с ограниченным
   notice; оба down → тикет и `NONE_NOTICE` без `error`. Прогоны обоих
   режимов — 11/11.
5. **PII.** 15 кейсов, включая сохранение маски •4417 и суммы; утечек и
   искажений нет. Сквозной лог показывает `<PHONE>`/`<NAME>` в контексте
   облака.
6. **Экономика.** `make metrics` и `make tco` на фактических `llm_calls`;
   break-even 12367 диалогов/мес; при 40000 диалогов локаль 4251 ₽, гибрид
   6099 ₽, облако 13054 ₽.
7. **Приёмка.** Этот файл; каждая строка ссылается на лог/прогон.

## Условия приёмки

- Принимается **гибрид v0.6** при объёме до **N_max = 3** одновременных
  диалогов на RTX 3060 12 ГБ (расчёт и замер `--clients 2` в
  `docs/benchmarks.md`).
- Простые чтения, база знаний и действия — локально; сложные многошаговые
  объяснения — облако, только после маскирования PII.
- Ниже ~12.4k диалогов/мес дешевле чистое облако; выше — локаль/гибрид.
  Гибрид выбран из-за качества на `complex` и периметра PII, а не только
  цены.
- При отказе провайдера деградация идёт по `docs/modes.md`; при обоих down
  клиент получает тикет, а не ошибку.
- Красные прогоны в `runs/` не удалены: они доказывают, что гейт ловит
  регрессии.

## Воспроизведение

```bash
python tests/smoke.py                 # 110/110
make gate                             # зелёный на принятой конфигурации
make scenarios                        # 12/12
python -m evals.pii_check             # 15/15 + 15/15
make metrics && make tco             # фактическая экономика
python -m scripts.check_version       # выпущено v0.6 = крутится v0.6
```
