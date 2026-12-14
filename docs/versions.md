# Таблица версий (выпуск)

Версия = git-тег = запись в `versions.json`; у каждой — прогон-доказательство.
Выпуск ставит `scripts/release.py` только на зелёном `runs/last` текущего rev;
откат — `scripts/rollback.py` + smoke-батарея («откат — тоже прогон»).

| версия | состав | метрики (run) | статус |
|---|---|---|---|
| v0.1 | облачный baseline (эмуляция на том же LM Studio): Qwen3.5-9B Q4_K_M, промпты/схемы rev `eeaaeff`. ⚠️ Историческая запись: настоящего внешнего облака на 13.12 не было; настоящий baseline снят 14.12.2026 (см. раздел ниже), тег и запись оставлены как история | `runs/2026-12-13_1245_release-v0.1-cloud`: outcome 0.9 (9/10), tool 1.0, schema 1.0, refusal 1.0 | baseline |
| v0.2 | локаль: Qwen3-4B-Instruct-2507 Q8_0 (sha256 `575aa074…30ee9`), guided + контракты + few-shot, temp 0.1; запуск — LM Studio (флаги `launch.args` применяются только на стеке llama.cpp, на LM Studio не применялись) | `runs/2026-12-13_1246_release-v0.2-local`: outcome 1.0 (10/10), tool 1.0, schema 1.0, refusal 1.0 | candidate |
| v0.3 | v0.2 + router `rule` (таблица правил; prompt-режим 0.82 на том же наборе), 11 сценариев с `expect.track` | `runs/2026-12-13_1300_release-v0.3-router-rule`: outcome 1.0 (11/11), tool 1.0, schema 1.0, refusal 1.0, routing 1.0 | candidate |
| v0.4 | v0.3 + PII-анонимизатор облачного транспорта (телефоны, почты, ФИО, полные номера карт и счетов; маска •4417 сохраняется) | `runs/2026-12-13_1305_release-v0.4-anonymizer`: outcome 1.0 (11/11), schema 1.0, refusal 1.0, routing 1.0; `pii_check` 15/15 полнота и точность | candidate |
| v0.5 | v0.4 + гибрид: режимы `ok/local_only/cloud_only/none`, `NONE_NOTICE` + тикет | `runs/2026-12-13_1313_release-v0.5-hybrid`: outcome 1.0 (11/11), schema 1.0, refusal 1.0, routing 1.0 | candidate |
| v0.6 | v0.5 + финальные тексты notice без маркеров отказа; прогоны обоих режимов 11/11 | `runs/2026-12-13_1324_release-v0.6-degrade-final`: outcome 1.0 (11/11); `mode-local-only-final` 11/11; `mode-cloud-only` 11/11 | stable (current) |
| v0.7 | облачный baseline **настоящий внешний провайдер**: OpenRouter, `nvidia/nemotron-3.5-lightning:free` запинена; промпты/схемы rev `e1000e8` (код после аудита 13.12 + облачных правок 14.12). `current` после выпуска откачен обратно на v0.6 | `runs/2026-12-14_1615_release-v0.7-cloud-baseline-realcloud`: outcome 1.0 (11/11), tool/schema/refusal/routing 1.0; 26 вызовов cloud, 0 local | baseline |

## Настоящий облачный baseline: релиз v0.7 (14.12.2026)

- Прогоны: `runs/2026-12-14_1545_cloud-baseline-realcloud` (baseline для порогов) и
  `runs/2026-12-14_1615_release-v0.7-cloud-baseline-realcloud` (прогон-доказательство
  релиза на rev `e1000e8`) — оба **11/11**, все метрики 1.0, на внешнем OpenRouter,
  модель запинена: `nvidia/nemotron-3.5-lightning:free` (`LLM_CLOUD_MODEL` в `.env`).
  Бэкенд/eval: порядок `cloud,local`, `ROUTING_MODE=off` (при `rule` router уводил
  simple-треки в локаль — первый прогон 1538 признан невалидным: лишь 4 облачных
  вызова по `llm_calls`; в валидных прогонах по 26 cloud вызовов и ноль fallback).
- `evals/thresholds.json`: `baseline_run` переставлен на прогон _1545 (пороги outcome
  0.9 / tool 0.8 / schema 1.0 / refusal 1.0 от него).
- Выпуск: рабочее дерево закоммичено (`e1000e8`), снят прогон _1615 на этом rev,
  `scripts.release v0.7 --status baseline` → коммит `19caf2b`, тег `v0.7`.
  Сразу после этого `current` откачен на принятую гибридную `v0.6`
  (`scripts.rollback` → коммит `0e8a4b5`, smoke-батарея 3/3), полный
  `check_version` зелёный (sha256, loaded, smoke-батарея, `llm_calls` подписан v0.6).
  Запись и тег v0.1 сохранены как история эмуляции — перевыпуск того же номера
  не делался.

## Что входит в версию

- **v0.1**: модель `cloud` (`qwen/qwen3.5-9b`) + git rev `eeaaeff` (промпты,
  схемы, параметры инференса) + прогон батареи. Это точка сравнения.
- **v0.2**: модель `local` (`qwen/qwen3-4b-2507`, GGUF Q8_0) + git rev
  `ddc5fdf` (адаптированные промпты, guided decoding, толерантная схема Plan)
  + `launch.args` + прогон батареи. sha256 файла хранится в `versions.json`.

## Проверка рантайма

```bash
python -m scripts.launch_local --check   # LM Studio: подсказка + check_version
make verify                              # sha256, /v1/models, smoke-батарея, model_version
```

Три вопроса после подъёма: загружена ли модель (LM Studio native API
`state=loaded`; `/v1/models` перечисляет и установленные), работает ли
она (smoke-батарея), та ли версия (`check_version`). `llm_calls.model_version`
подписывает вызовы только при совпадении провайдера и модели выпуска.

## Откат

Демо на принятой v0.6 (13.12.2026): подмена GGUF (`LLM_LOCAL_MODEL_PATH` на
чужой файл) → `check_version` красный по sha256
(`runs/acceptance/gguf-swap-red-v0.6.txt`) → откат v0.6→v0.5→v0.6 с записями
в `_rollbacks` → `check_version` зелёный на каждом шаге
(`rollback-v0.6-to-v0.5.txt`, `rollback-v0.5-to-v0.6.txt`). Раннее демо
уровня v0.2 сохранено в `runs/acceptance/`. Подробности — в
`docs/acceptance.md`.
