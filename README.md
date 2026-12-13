# AI-чат банковского приложения на локальной модели

[![hexlet-check](https://github.com/sergeloie/llm-developer-project-455/actions/workflows/hexlet-check.yml/badge.svg)](https://github.com/sergeloie/llm-developer-project-455/actions)

Переведите готовый агентный чат банка с облачной модели на локальную и управляйте модельным слоем как продуктом. Вы подключите локальный сервер модели к пулу провайдеров и замерите его, соберёте eval-батарею с порогами от облачного baseline и доведёте локаль до зелёного гейта. Затем выпустите версию с чексуммой и откатом, добавите маршрутизацию запросов и маскирование персональных данных, соберёте гибрид с деградацией при отказе провайдера и посчитаете стоимость диалога и точку окупаемости.

Учебный проект Хекслета: https://ru.hexlet.io/programs/llm-developer


## Стек

- Python

## Установка

Нужны Python 3.12+, Docker (Postgres+pgvector) и любой OpenAI-совместимый
endpoint модели: облако и/или локальный сервер (LM Studio, Ollama, llama.cpp,
vLLM). На Windows проект удобнее вести в WSL2.

```bash
git clone https://github.com/sergeloie/llm-developer-project-455.git
cd llm-developer-project-455
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # LLM_CLOUD_* / LLM_LOCAL_* и порядок пула
make infra && make migrate && make seed
```

## Использование

```bash
make stand      # :8100 — веб-чат и моки банка
make pdp        # :9100 — политики прав
make guardrail  # :8300 — проверки безопасности
make actions    # :8220 — action-MCP
make api        # :8000 — backend и оркестратор
python tests/smoke.py            # проверки контура и модельного слоя
make gate                        # батарея против thresholds.json
make scenarios                   # матрица диалогов
make metrics && make tco         # экономика на llm_calls
```

Модельный слой живёт в `inference/`, eval-батарея — в `evals/scenarios/`,
история прогонов — в `runs/`. Итоговые артефакты: `docs/benchmarks.md`,
`docs/versions.md`, `docs/economics.md`, `docs/modes.md`, `docs/acceptance.md`.

---

<details>
<summary>Автоматические тесты Хекслета</summary>

Тесты запускаются на каждый коммит. За запуск отвечает файл `.github/workflows/hexlet-check.yml` — не удаляйте и не переименовывайте ни его, ни репозиторий.

</details>

## О Хекслете

[Хекслет](https://ru.hexlet.io/) — школа программирования: авторские программы обучения с практикой, поддержкой наставников и реальными проектами, которые остаются в резюме. Этот репозиторий — один из таких проектов.
