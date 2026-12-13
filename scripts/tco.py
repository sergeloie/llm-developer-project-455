"""TCO-калькулятор: локаль против облака против гибрида, точка break-even.

    python -m scripts.tco --hardware-cost 150000 --power-w 450 --kwh-price 6 \
        --amort-years 3 --dialogs-per-month 50000
    python -m scripts.tco --rent-monthly 25000 --dialogs-per-month 50000
    python -m scripts.tco --from-llm-calls        # фактические средние из llm_calls
    python -m scripts.tco --from-llm-calls --local-share 0.7   # доли гибрида по трекам

Выход — стоимость диалога на трёх конфигурациях и объём диалогов в
месяц, после которого локаль дешевле облака (break-even). Числа — из
ваших замеров и llm_calls, не из брошюр.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

HOURS_PER_MONTH = 24 * 30
DEFAULT_TOKENS_PER_TURN = 900  # in+out на вызов, калибруется по llm_calls
DEFAULT_CALLS_PER_DIALOG = 4


def _avg_from_llm_calls() -> tuple[float, int]:
    """(токенов на вызов, вызовов на диалог) по факту llm_calls."""
    from core import db

    row = db.fetchone(
        "select avg(input_tokens + output_tokens) as tok, count(*) as calls from llm_calls"
    )
    tok = float(row["tok"]) if row and row["tok"] else DEFAULT_TOKENS_PER_TURN
    dialogs = db.fetchone("select count(distinct trace_id) as n from llm_calls where trace_id <> ''")
    calls = DEFAULT_CALLS_PER_DIALOG
    if dialogs and dialogs["n"]:
        calls = max(1.0, float(row["calls"]) / float(dialogs["n"]))
    return tok, round(calls)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hardware-cost", type=float, default=150000,
                        help="разовая покупка железа, ₽ (или --rent-monthly)")
    parser.add_argument("--rent-monthly", type=float, default=0,
                        help="аренда GPU-сервера в месяц, ₽")
    parser.add_argument("--power-w", type=float, default=450, help="потребление стенда, Вт")
    parser.add_argument("--kwh-price", type=float, default=6.0, help="₽ за кВт·ч")
    parser.add_argument("--amort-years", type=float, default=3, help="амортизация железа, лет")
    parser.add_argument("--dialogs-per-month", type=float, default=50000)
    parser.add_argument("--tokens-per-call", type=float, default=0, help="in+out, шт; 0 — из llm_calls")
    parser.add_argument("--calls-per-dialog", type=float, default=0, help="0 — из llm_calls")
    parser.add_argument("--from-llm-calls", action="store_true", help="средние из llm_calls")
    parser.add_argument("--local-share", type=float, default=0.8,
                        help="доля вызовов гибрида на локали, 0..1 (по трекам llm_calls)")
    parser.add_argument("--out", default="", help="путь для markdown (по умолчанию stdout)")
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")

    tokens_per_call = args.tokens_per_call
    calls_per_dialog = args.calls_per_dialog
    if args.from_llm_calls and (tokens_per_call <= 0 or calls_per_dialog <= 0):
        avg_tokens, avg_calls = _avg_from_llm_calls()
        tokens_per_call = tokens_per_call or avg_tokens
        calls_per_dialog = calls_per_dialog or avg_calls
    tokens_per_call = tokens_per_call or DEFAULT_TOKENS_PER_TURN
    calls_per_dialog = calls_per_dialog or DEFAULT_CALLS_PER_DIALOG
    tokens_per_dialog = tokens_per_call * calls_per_dialog

    cloud_in = float(os.environ.get("LLM_CLOUD_PRICE_IN_RUB_PER_1M", "60"))
    cloud_out = float(os.environ.get("LLM_CLOUD_PRICE_OUT_RUB_PER_1M", "180"))
    cloud_price = 0.8 * cloud_in + 0.2 * cloud_out
    local_price = float(os.environ.get("LLM_LOCAL_RUB_PER_1M", "2"))

    if args.rent_monthly > 0:
        hardware_monthly = args.rent_monthly
    else:
        hardware_monthly = args.hardware_cost / max(args.amort_years * 12, 1)
    electricity = args.power_w / 1000 * HOURS_PER_MONTH * args.kwh_price
    local_fixed = hardware_monthly + electricity

    dialogs = args.dialogs_per_month
    millions = dialogs * tokens_per_dialog / 1_000_000

    cloud_total = millions * cloud_price
    local_variable = millions * local_price
    local_total = local_fixed + local_variable
    share = min(max(args.local_share, 0.0), 1.0)
    hybrid_variable = millions * (share * local_price + (1 - share) * cloud_price)
    hybrid_fixed = local_fixed * share
    hybrid_total = hybrid_fixed + hybrid_variable

    def per_dialog(total: float) -> str:
        return f"{total / dialogs:.2f}" if dialogs else "0.00"

    def rub(value: float) -> str:
        return str(int(round(value)))

    lines = [
        "# TCO: облако / локаль / гибрид",
        "",
        f"Входы: диалогов/мес {int(dialogs)}, токенов на вызов {int(tokens_per_call)}, "
        f"вызовов на диалог {int(calls_per_dialog)}; облако {cloud_price:.0f} ₽/1M (смешанная), "
        f"локаль {local_price:.0f} ₽/1M; гибрид local_share={share:.2f}.",
        "",
        "| конфигурация | фиксированные, ₽/мес | переменные, ₽/мес | итого, ₽/мес | ₽ за диалог |",
        "|---|---|---|---|---|",
        f"| облако | 0 | {rub(cloud_total)} | {rub(cloud_total)} | {per_dialog(cloud_total)} |",
        f"| локаль | {rub(local_fixed)} | {rub(local_variable)} | {rub(local_total)} | {per_dialog(local_total)} |",
        f"| гибрид | {rub(hybrid_fixed)} | {rub(hybrid_variable)} | {rub(hybrid_total)} | {per_dialog(hybrid_total)} |",
        "",
    ]
    cloud_per_dialog = tokens_per_dialog / 1_000_000 * cloud_price
    local_per_dialog = tokens_per_dialog / 1_000_000 * local_price
    margin = cloud_per_dialog - local_per_dialog
    if margin > 0:
        break_even = local_fixed / margin
        lines += [
            f"break-even: {int(round(break_even))} диалогов/мес "
            f"(при меньшем объёме дешевле облако, при большем — локаль).",
            f"При {int(dialogs)} диалогах/мес локаль выгоднее облака "
            f"на {rub(cloud_total - local_total)} ₽/мес."
            if local_total < cloud_total else
            f"При {int(dialogs)} диалогах/мес облако дешевле локали "
            f"на {rub(local_total - cloud_total)} ₽/мес.",
        ]
    else:
        lines.append("break-even: нет — локаль не окупается при этих ценах.")

    report = "\n".join(lines) + "\n"
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report, encoding="utf-8")
        print(f"отчёт: {out_path}")
    else:
        print(report, end="")


if __name__ == "__main__":
    main()

