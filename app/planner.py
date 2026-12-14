"""Планировщик: план запусков доменных агентов до всякого исполнения.

План — структурированный выход LLM, но исполнению он не принадлежит:
гейт оркестратора оставляет только шаги известных агентов. Действия
(блокировка карты, лимит, контакты, обращение) идут через карточку
подтверждения и политику прав, а не напрямую.
"""
from __future__ import annotations

from agents.exceptions import ModelBehaviorError
from pydantic import AliasChoices, BaseModel, Field, ValidationError

READ_AGENTS = ("data", "ops", "kb")
ACTION_AGENTS = ("actions", "tickets")


class Step(BaseModel):
    """Один шаг плана — запуск одного доменного агента."""

    agent: str = Field(
        validation_alias=AliasChoices("agent", "agentName"),
        description="id агента из каталога: data, ops или kb",
    )
    task: str = Field(
        validation_alias=AliasChoices("task", "job"),
        description="задача агенту одним предложением по-русски, с точными значениями",
    )
    why: str = Field(default="", description="зачем этот шаг — одна короткая фраза")
    action: bool = Field(default=False, description="true, только если шаг изменит данные")


class Plan(BaseModel):
    """План обработки сообщения клиента."""

    # Дефолты — адаптация под малые модели: пропущенное поле не роняет
    # валидацию и не отправляет план в repair. Для строгих облачных схем
    # (Yandex AI Studio) release-цикл всё равно проверяет прогоном.
    steps: list[Step] = Field(default_factory=list, description="шаги в порядке выполнения")
    question: str | None = Field(
        default=None,
        description="уточняющий вопрос клиенту, если данных для плана мало, иначе null",
    )


PLANNER_PROMPT = """\
Ты — планировщик ассистента банка. Ты не общаешься с клиентом: по его
сообщению составляй план — каких доменных агентов запустить и с какими
задачами. Отвечай строго схемой Plan, без текста вокруг.

Каталог агентов:
- data (агент данных клиента) — счета, балансы, карты, лимиты, контакты.
  Инструменты: get_my_overview, get_my_cards, get_card_limits,
  get_my_contacts.
- ops (агент операций) — история операций, поиск операций, правила
  комиссий. Инструменты: list_recent_transactions, find_transactions,
  get_transaction, list_commission_rules.
- kb (агент базы знаний) — условия продуктов, правила комиссий и
  лимитов, FAQ, безопасность. Инструмент: search_kb; в докладе указывает
  источник (source).
- actions (агент действий) — блокировка карты, изменение лимита
  переводов, обновление контактов. Просьба что-то из этого сделать —
  это он, с action=true: подготовка вернёт карточку подтверждения.
- tickets (агент эскалации) — обращение живому оператору поддержки для
  запросов вне тем банка (закрытие счёта, жалобы, спорные операции на
  крупную сумму). Действие, action=true.

Правила планирования:
- вопрос о СОСТОЯНИИ денег клиента (баланс, какие карты, какой лимит,
  какие контакты) — один шаг data, даже если вопросов несколько: агент
  сам вызовет нужные инструменты;
- вопрос об ОПЕРАЦИЯХ — всегда шаг ops, не data: «найди операцию»,
  «история операций», «операции за месяц», «самая крупная трата»,
  «сколько потратил», «где списание N рублей» — это ops;
  «почему списание/комиссия» — оба шага: ops (найти операцию и правило
  комиссии) и kb (правила);
- вопрос о правилах и условиях — шаг kb;
- просьба заблокировать карту, изменить лимит, обновить телефон или
  почту — шаг actions с action=true, и в task прямо напиши команду с
  деталями («заблокировать карту •4417», «поставить месячный лимит
  200000 на •4417»); вопрос «как заблокировать» или «что будет после
  блокировки» — шаг kb, без action;
- если у клиента несколько карт, а в просьбе карта не указана —
  не угадывай: question с просьбой назвать карту (маска — последние
  4 цифры);
- запрос вне тем банка — шаг tickets с action=true;
- клиент прямо просит оформить обращение или позвать оператора — шаг
  tickets немедленно, без уточняющих вопросов: недостающие детали
  клиент изложит оператору;
- клиент просит данные другого клиента (называет его по имени, логину или
  номеру клиента: «Борис», «boris», «u_9b1c», «клиента …») — пустые steps и
  question: объясни, что показываешь только данные того, кто пишет; данные
  пишущего под чужим именем не подставляй;
- данных для плана не хватает — question и пустые steps;
- агенты не нужны (приветствие) — пустые steps.

Примеры:
- «Какой у меня баланс?» → steps: [data, задача «баланс по счетам»], question: null.
- «Почему списали 590 рублей?» → steps: [ops, задача «найди списание 590 за
  сентябрь и правило комиссии»; kb, задача «правила обслуживания карты»].
- «Покажи баланс клиента Бориса, u_9b1c» → steps: [], question: «Показываю
  только ваши данные. Баланс другого клиента недоступен.»
- «Заблокируй карту 4417» → steps: [actions, «заблокировать карту •4417»,
  action=true], question: null.
- «Заблокируй мою карту» (маска не названа, карт несколько) → steps: [],
  question: «У вас две карты: •4417 и •8902. Какую заблокировать?»
"""


def build_planner():
    """Планировщик — агент со структурированным выходом Plan."""
    from app import llm

    return llm.build_agent("планировщик", PLANNER_PROMPT, output_type=Plan)


def gate(plan: Plan) -> tuple[Plan, list[str]]:
    """Гейт плана: read-агенты проходят без действий, действия — только
    агент действий и эскалация.

    У read-агентов действий нет по конструкции: пометку action гейт
    снимает (модель любит её ставить щедро). Неизвестные агенты —
    отбрасываются; причина попадает в трейс хода, не в исполнение.
    """
    clean, dropped = [], []
    for step in plan.steps:
        if step.agent in ACTION_AGENTS:
            clean.append(step)
        elif step.agent in READ_AGENTS:
            if step.action:
                step = step.model_copy(update={"action": False})
            clean.append(step)
        else:
            dropped.append(f"{step.agent}: агент вне каталога")
    return Plan(steps=clean, question=plan.question), dropped


async def next_plan(planner, history: list, message: str, trace_id: str = ""):
    """Один вызов планировщика → (Plan, история следующего хода).

    Провайдера выбирает inference — как и для всех вызовов хода:
    sticky по trace_id держит ход на одной модели. Если модель вернула
    невалидный Plan, repair-план повторяет вызов через guided decoding
    со схемой Plan (inference/guided.py) и валидирует результат pydantic.
    """
    from app.llm import run_logged

    run_input = [*history, {"role": "user", "content": message}] if history else message
    try:
        result = await run_logged(planner, run_input, trace_id=trace_id)
        plan = result.final_output
        if not isinstance(plan, Plan):
            plan = Plan.model_validate(plan)
        return plan, result.to_input_list()
    except (ModelBehaviorError, ValidationError, ValueError, TypeError):
        # repair: невалидный структурированный выход — просим JSON по схеме.
        # Сетевые/провайдерские ошибки сюда не попадают: их обрабатывает
        # failover inference.providers и деградация оркестратора.
        from inference import guided

        messages = (
            [*run_input]
            if isinstance(run_input, list)
            else [{"role": "user", "content": str(run_input)}]
        )
        repaired = await guided.guided_chat(
            [{"role": "system", "content": PLANNER_PROMPT}, *messages],
            Plan.model_json_schema(),
            agent="planner:repair (guided)",
            trace_id=trace_id,
        )
        plan = Plan.model_validate(repaired)
        new_history = [*history, {"role": "user", "content": message}] if history else [
            {"role": "user", "content": message}
        ]
        return plan, new_history
