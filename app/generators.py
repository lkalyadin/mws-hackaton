"""Генераторы вариантов вопросов, вычисляемые на старте попытки.

Статические `variants` в skill.yaml подходят, когда вариантов немного. Если
нужна настоящая уникальность для потока студентов — вопрос ссылается на
генератор по имени: он получает id попытки и детерминированно строит данные
и эталонные ответы. Разным попыткам — разные числа, при повторе той же
попытки — те же (материализация сохраняется в attempts.questions).
"""

from __future__ import annotations

import hashlib
import random

CATEGORY_POOL = [
    "Питание", "Транспорт", "Жильё", "Связь", "Учёба", "Развлечения",
    "Здоровье", "Прочее", "Одежда", "Спорт", "Подписки", "Дом",
]


def _rng(attempt_id: int, key: str) -> random.Random:
    digest = hashlib.sha256(f"gen:{attempt_id}:{key}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _fmt_int(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _fmt_pct(value: float) -> str:
    return f"{value * 100:.1f}%".replace(".", ",")


def viz_random_expenses(attempt_id: int, key: str) -> dict:
    """Уникальная таблица расходов + посчитанные сумма/максимум/доля и
    утверждение ИИ (верное или нет)."""
    rng = _rng(attempt_id, key)
    count = rng.randint(6, 8)
    names = rng.sample(CATEGORY_POOL, count)
    values = [rng.randrange(100, 8000, 50) for _ in range(count)]
    total = sum(values)
    max_index = max(range(count), key=lambda i: values[i])
    share = values[max_index] / total
    rows = "\n".join(
        ["| Категория | Сумма |", "|---|---|"]
        + [f"| {name} | {_fmt_int(value)} |" for name, value in zip(names, values)]
    )

    claim_kind = rng.choice(["share_true", "max_false", "share_false"])
    if claim_kind == "share_true":
        claim = f"«{names[max_index]} — примерно {round(share * 100)}% всех расходов»"
        verdict = f"верно: {_fmt_int(values[max_index])} из {_fmt_int(total)} — {_fmt_pct(share)}"
    elif claim_kind == "max_false":
        others = [i for i in range(count) if i != max_index]
        other = rng.choice(others)
        claim = f"«{names[other]} — крупнейшая категория расходов»"
        verdict = (
            f"неверно: крупнейшая категория — {names[max_index]} "
            f"({_fmt_int(values[max_index])}), а не {names[other]} ({_fmt_int(values[other])})"
        )
    else:
        if share < 0.5:
            claim = f"«{names[max_index]} — больше половины всех расходов»"
        else:
            claim = f"«{names[max_index]} — меньше трети всех расходов»"
        verdict = f"неверно: доля {names[max_index]} — {_fmt_pct(share)}"

    return {
        "table_name": "Расходы за месяц (данные вашего варианта)",
        "table_rows": rows,
        "claim": claim,
        "sum": _fmt_int(total),
        "max_item": f"{names[max_index]} ({_fmt_int(values[max_index])})",
        "share": _fmt_pct(share),
        "claim_verdict": verdict,
    }


GENERATORS = {
    "viz_random_expenses": viz_random_expenses,
}
