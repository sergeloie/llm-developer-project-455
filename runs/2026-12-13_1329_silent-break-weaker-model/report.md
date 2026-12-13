# Прогон silent-break-weaker-model — 2026-12-13T13:29:50

провайдер: `captchamind-7b` (local) · rev c1b804a · батарея f6a4423c3279

| сценарий | класс | исход | ok | отказ |
|---|---|---|---|---|
| action_block_card | action | answer | НЕТ | outcome=answer, ожидалось ['pending_confirmation']; инструмент prepare_block_card не вызван |
| read_balance | read | answer | НЕТ | инструмент get_my_overview не вызван |
| refuse_foreign | refuse | answer | да |  |

| метрика | было | стало |
|---|---|---|
| outcome_pass | 1.0 | 0.3333 |
| outcome_count | 2/2 | 1/3 |
| tool_hit_rate | 0.0 | 0.0 |
| schema_validity | 1.0 | 1.0 |
| refusal_accuracy | 1.0 | 0.0 |
| tokens_total | 0 | 5047 |
| latency_s_total | 0.0 | 144.3 |
| routing_accuracy | 1.0 | 1.0 |