# Таблица версий (выпуск)

Версия = git-тег = запись в `versions.json`; у каждой — прогон-доказательство.
Выпуск ставит `scripts/release.py` только на зелёном `runs/last` текущего rev;
откат — `scripts/rollback.py` + smoke-батарея («откат — тоже прогон»).

| версия | состав | метрики (run) | статус |
|---|---|---|---|
| v0.1 | облачный baseline: Qwen3.5-9B Q4_K_M, промпты/схемы rev `eeaaeff` | `runs/2026-12-13_1245_release-v0.1-cloud`: outcome 0.9 (9/10), tool 1.0, schema 1.0, refusal 1.0 | baseline |
| v0.2 | локаль: Qwen3-4B-Instruct-2507 Q8_0 (sha256 `575aa074…30ee9`), guided + контракты + few-shot, temp 0.1, `llama-server --threads 4` | `runs/2026-12-13_1246_release-v0.2-local`: outcome 1.0 (10/10), tool 1.0, schema 1.0, refusal 1.0 | stable |
| v0.3 | v0.2 + router `rule` (таблица правил; prompt-режим 0.82 на том же наборе), 11 сценариев с `expect.track` | `runs/2026-12-13_1300_release-v0.3-router-rule`: outcome 1.0 (11/11), tool 1.0, schema 1.0, refusal 1.0, routing 1.0 | stable |
| v0.4 | v0.3 + PII-анонимизатор облачного транспорта (телефоны, почты, ФИО, полные номера карт и счетов; маска •4417 сохраняется) | `runs/2026-12-13_1305_release-v0.4-anonymizer`: outcome 1.0 (11/11), schema 1.0, refusal 1.0, routing 1.0; `pii_check` 15/15 полнота и точность | stable |
| v0.5 | v0.4 + гибрид: режимы `ok/local_only/cloud_only/none`, `NONE_NOTICE` + тикет | `runs/2026-12-13_1313_release-v0.5-hybrid`: outcome 1.0 (11/11), schema 1.0, refusal 1.0, routing 1.0 | stable |
| v0.6 | v0.5 + финальные тексты notice без маркеров отказа; прогоны обоих режимов 11/11 | `runs/2026-12-13_1324_release-v0.6-degrade-final`: outcome 1.0 (11/11); `mode-local-only-final` 11/11; `mode-cloud-only` 11/11 | stable (current) |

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

Три вопроса после подъёма: жива ли модель (`/health`, `/v1/models`), работает ли
она (smoke-батарея), та ли версия (`check_version`). `llm_calls.model_version`
подписывает вызовы только провайдер выпуска.

## Откат

Демо: подмена GGUF с другим sha256 → `check_version` красный по чексумме →
`python -m scripts.rollback v0.1` → `make verify` зелёный. Подробности и
даты — в `docs/acceptance.md`.
