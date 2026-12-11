#!/usr/bin/env python3
"""Сгенерировать учебные графики (PNG) для вопросов курса визуализации.

Сюжеты намеренно содержат типовые ошибки (обрезанная ось, пирог на 8 категорий,
две шкалы на одной оси) — студент должен их найти и объяснить.
Данные: demo_viz (OWID CPI во Франции) + синтетические наборы.
"""

from __future__ import annotations

import pathlib
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import psycopg  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402

ASSETS = ROOT / "skills" / "viz-task" / "assets"
BLUE = "#4C7CF3"
DARK = "#1f2a44"


def setup() -> None:
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 13,
        "axes.edgecolor": "#9aa4b2",
        "axes.labelcolor": DARK,
        "text.color": DARK,
        "xtick.color": DARK,
        "ytick.color": DARK,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
    })


def truncated_axis() -> None:
    months = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг"]
    revenue = [104, 106, 105, 108, 107, 110, 109, 112]
    fig, ax = plt.subplots(figsize=(9, 5.2), dpi=150)
    bars = ax.bar(months, revenue, color=BLUE, width=0.62)
    ax.set_ylim(100, 113)  # намеренно обрезанная ось
    ax.set_title("Выручка по месяцам, 2024", fontsize=16, loc="left")
    ax.set_ylabel("тыс. руб.")
    for bar, value in zip(bars, revenue):
        ax.text(bar.get_x() + bar.get_width() / 2, value + 0.15, str(value),
                ha="center", va="bottom", fontsize=11)
    ax.grid(axis="y", color="#eef1f6")
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(ASSETS / "chart_truncated_axis.png")
    plt.close(fig)


def pie_many() -> None:
    labels = ["A", "B", "C", "D", "E", "F", "G", "H"]
    values = [500, 1500, 3000, 750, 1250, 2000, 600, 900]
    colors = ["#4C7CF3", "#7FA2F6", "#A9C1FA", "#D3E0FC",
              "#5B8DEF", "#8FB0F5", "#B9CDF8", "#E0EAFD"]
    fig, ax = plt.subplots(figsize=(8.5, 6), dpi=150)
    ax.pie(values, labels=labels, autopct="%1.0f%%", colors=colors,
           startangle=90, counterclock=False,
           textprops={"fontsize": 13})
    ax.set_title("Бюджет проектов", fontsize=16)
    fig.tight_layout()
    fig.savefig(ASSETS / "chart_pie_many.png")
    plt.close(fig)


def cpi_two_series() -> list[tuple[int, float, float | None]]:
    with psycopg.connect(settings.db_dsn, autocommit=True) as conn:
        rows = conn.execute(
            """select year, consumer_price_index_2010_100
               from demo_viz.owid_consumer_price_index
               where entity = 'France' and year between 2000 and 2023
               order by year"""
        ).fetchall()
    series = []
    previous = None
    for year, cpi in rows:
        rate = None if previous is None else round((cpi / previous - 1) * 100, 2)
        series.append((year, cpi, rate))
        previous = cpi

    years = [row[0] for row in series]
    cpi_values = [row[1] for row in series]
    inflation = [row[2] for row in series]

    fig, ax = plt.subplots(figsize=(9.5, 5.2), dpi=150)
    ax.plot(years, cpi_values, color=BLUE, linewidth=2.4)
    ax.plot(years[1:], [v for v in inflation[1:]], color="#E05656", linewidth=2.4)
    ax.set_title("Цены и инфляция во Франции, 2000–2023", fontsize=15, loc="left")
    ax.set_ylabel("значение")
    ax.grid(color="#eef1f6")
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(ASSETS / "chart_cpi_two_series.png")
    plt.close(fig)
    return series


def no_units() -> None:
    weeks = ["нед 1", "нед 2", "нед 3", "нед 4", "нед 5", "нед 6"]
    values = [1.8, 1.9, 2.1, 2.0, 2.3, 2.4]
    fig, ax = plt.subplots(figsize=(8.6, 5), dpi=150)
    bars = ax.bar(weeks, values, color=BLUE, width=0.6)
    ax.set_title("Конверсия", fontsize=16, loc="left")
    ax.set_ylim(0, 3)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value + 0.05, str(value).replace(".", ","),
                ha="center", va="bottom", fontsize=11)
    ax.grid(axis="y", color="#eef1f6")
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(ASSETS / "chart_no_units.png")
    plt.close(fig)


def truncated_line() -> None:
    days = [f"{d} мая" for d in range(1, 11)]
    users = [1000, 1008, 1015, 1012, 1024, 1036, 1040, 1052, 1066, 1080]
    fig, ax = plt.subplots(figsize=(9, 5), dpi=150)
    ax.plot(days, users, color=BLUE, linewidth=2.4, marker="o", markersize=4)
    ax.set_ylim(950, 1100)  # намеренно обрезанная ось
    ax.set_title("Активные пользователи, май", fontsize=16, loc="left")
    ax.set_ylabel("пользователи")
    ax.grid(color="#eef1f6")
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(ASSETS / "chart_truncated_line.png")
    plt.close(fig)


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    setup()
    truncated_axis()
    pie_many()
    series = cpi_two_series()
    no_units()
    truncated_line()
    print("готово:")
    for name in ("chart_truncated_axis.png", "chart_pie_many.png", "chart_cpi_two_series.png",
                 "chart_no_units.png", "chart_truncated_line.png"):
        path = ASSETS / name
        print(f"  {path.name}  {path.stat().st_size // 1024} КБ")
    print("CPI/инфляция по годам:", series)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
