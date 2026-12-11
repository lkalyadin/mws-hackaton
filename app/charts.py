"""Инлайн-SVG графики для вопросов: рисуем в HTML, без PNG-файлов.

Спецификация графика хранится в материализованном вопросе (meta) и рендерится
в сообщение как SVG. Сюжеты могут быть намеренно «неправильными» (обрезанная
ось, смешение шкал, пирог на много категорий) — это учебный материал.
"""

from __future__ import annotations

import html
import math

from markupsafe import Markup

WIDTH = 760
HEIGHT = 420
MARGIN_LEFT = 64
MARGIN_RIGHT = 24
MARGIN_TOP = 56
MARGIN_BOTTOM = 56
INNER_W = WIDTH - MARGIN_LEFT - MARGIN_RIGHT
INNER_H = HEIGHT - MARGIN_TOP - MARGIN_BOTTOM
BLUE = "#4C7CF3"
RED = "#E05656"
GRID = "#E7EBF3"
INK = "#2F2F2F"
MUTED = "#8A93A6"
PALETTE = ["#4C7CF3", "#7FA2F6", "#A9C1FA", "#D3E0FC",
           "#5B8DEF", "#8FB0F5", "#B9CDF8", "#E0EAFD"]


def _esc(value: object) -> str:
    return html.escape(str(value))


def _num(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _title(spec: dict) -> str:
    return f'<text x="16" y="30" font-size="17" font-weight="600" fill="{INK}">{_esc(spec.get("title", ""))}</text>'


def _axis_y(ticks: list[float], y_min: float, y_max: float) -> list[str]:
    parts = []
    for value in ticks:
        y = MARGIN_TOP + INNER_H - (value - y_min) / (y_max - y_min) * INNER_H
        parts.append(
            f'<line x1="{MARGIN_LEFT}" y1="{y:.1f}" x2="{MARGIN_LEFT + INNER_W}" y2="{y:.1f}" '
            f'stroke="{GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{MARGIN_LEFT - 10}" y="{y + 4:.1f}" font-size="12" fill="{MUTED}" '
            f'text-anchor="end">{_esc(round(value, 2))}</text>'
        )
    return parts


def _bar(spec: dict) -> str:
    labels = [str(item) for item in spec["labels"]]
    values = [float(item) for item in spec["values"]]
    y_min = float(spec.get("y_min", 0))
    y_max = float(spec.get("y_max", max(values) * 1.15 or 1))
    parts = [_title(spec)]
    ticks = [y_min + (y_max - y_min) * i / 4 for i in range(5)]
    parts += _axis_y(ticks, y_min, y_max)
    step = INNER_W / max(len(values), 1)
    bar_w = step * 0.6
    for index, value in enumerate(values):
        x = MARGIN_LEFT + step * index + (step - bar_w) / 2
        y = MARGIN_TOP + INNER_H - (value - y_min) / (y_max - y_min) * INNER_H
        height = MARGIN_TOP + INNER_H - y
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{height:.1f}" '
            f'fill="{spec.get("color", BLUE)}" rx="2"/>'
        )
        if spec.get("value_labels"):
            label = f"{value:g}".replace(".", ",")
            parts.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{y - 6:.1f}" font-size="12" fill="{INK}" '
                f'text-anchor="middle">{_esc(label)}</text>'
            )
        parts.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{MARGIN_TOP + INNER_H + 22:.1f}" font-size="12" '
            f'fill="{MUTED}" text-anchor="middle">{_esc(labels[index])}</text>'
        )
    if spec.get("y_label"):
        parts.append(
            f'<text x="18" y="{MARGIN_TOP + INNER_H / 2}" font-size="12" fill="{MUTED}" '
            f'transform="rotate(-90 18 {MARGIN_TOP + INNER_H / 2})" text-anchor="middle">'
            f'{_esc(spec["y_label"])}</text>'
        )
    return "".join(parts)


def _line(spec: dict) -> str:
    labels = [str(item) for item in spec["labels"]]
    series = spec["series"]
    all_values = [v for item in series for v in map(_num, item["values"]) if v is not None]
    y_min = float(spec.get("y_min", min(all_values)))
    y_max = float(spec.get("y_max", max(all_values) * 1.05 or 1))
    if y_max == y_min:
        y_max = y_min + 1
    parts = [_title(spec)]
    ticks = [y_min + (y_max - y_min) * i / 4 for i in range(5)]
    parts += _axis_y(ticks, y_min, y_max)
    step = INNER_W / max(len(labels) - 1, 1)
    colors = [BLUE, RED, "#669768"]
    for series_index, item in enumerate(series):
        points = []
        for index, raw in enumerate(item["values"]):
            value = _num(raw)
            if value is None:
                points.append(None)
                continue
            x = MARGIN_LEFT + step * index
            y = MARGIN_TOP + INNER_H - (value - y_min) / (y_max - y_min) * INNER_H
            points.append((x, y))
        polyline = " ".join(f"{x:.1f},{y:.1f}" for x, y in points if x is not None)
        parts.append(
            f'<polyline points="{polyline}" fill="none" stroke="{colors[series_index % len(colors)]}" '
            f'stroke-width="2.4" stroke-linejoin="round"/>'
        )
        for x, y in points:
            if x is not None:
                parts.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" '
                    f'fill="{colors[series_index % len(colors)]}"/>'
                )
    label_step = max(1, len(labels) // 8)
    for index, label in enumerate(labels):
        if index % label_step == 0 or index == len(labels) - 1:
            x = MARGIN_LEFT + step * index
            parts.append(
                f'<text x="{x:.1f}" y="{MARGIN_TOP + INNER_H + 22:.1f}" font-size="11" '
                f'fill="{MUTED}" text-anchor="middle">{_esc(label)}</text>'
            )
    if spec.get("y_label"):
        parts.append(
            f'<text x="18" y="{MARGIN_TOP + INNER_H / 2}" font-size="12" fill="{MUTED}" '
            f'transform="rotate(-90 18 {MARGIN_TOP + INNER_H / 2})" text-anchor="middle">'
            f'{_esc(spec["y_label"])}</text>'
        )
    if spec.get("legend"):
        for series_index, item in enumerate(series):
            x = MARGIN_LEFT + 8 + series_index * 160
            parts.append(
                f'<rect x="{x}" y="{HEIGHT - 26}" width="12" height="12" rx="2" '
                f'fill="{colors[series_index % len(colors)]}"/>'
                f'<text x="{x + 18}" y="{HEIGHT - 16}" font-size="12" fill="{MUTED}">'
                f'{_esc(item.get("name", ""))}</text>'
            )
    return "".join(parts)


def _pie(spec: dict) -> str:
    labels = [str(item) for item in spec["labels"]]
    values = [float(item) for item in spec["values"]]
    total = sum(values) or 1
    cx = WIDTH / 2 - 60
    cy = MARGIN_TOP + INNER_H / 2
    radius = min(INNER_H, WIDTH / 2) / 2 - 20
    parts = [_title(spec)]
    angle = -math.pi / 2
    for index, value in enumerate(values):
        share = value / total
        end = angle + share * 2 * math.pi
        x1 = cx + radius * math.cos(angle)
        y1 = cy + radius * math.sin(angle)
        x2 = cx + radius * math.cos(end)
        y2 = cy + radius * math.sin(end)
        large = 1 if share > 0.5 else 0
        color = PALETTE[index % len(PALETTE)]
        parts.append(
            f'<path d="M {cx:.1f} {cy:.1f} L {x1:.1f} {y1:.1f} '
            f'A {radius:.1f} {radius:.1f} 0 {large} 1 {x2:.1f} {y2:.1f} Z" '
            f'fill="{color}" stroke="#FFFFFF" stroke-width="1.5"/>'
        )
        mid = angle + share * math.pi
        tx = cx + radius * 0.65 * math.cos(mid)
        ty = cy + radius * 0.65 * math.sin(mid)
        parts.append(
            f'<text x="{tx:.1f}" y="{ty + 4:.1f}" font-size="12" fill="#FFFFFF" '
            f'text-anchor="middle">{round(share * 100)}%</text>'
        )
        angle = end
    for index, label in enumerate(labels):
        y = MARGIN_TOP + 8 + index * 22
        parts.append(
            f'<rect x="{WIDTH - 180}" y="{y}" width="12" height="12" rx="2" '
            f'fill="{PALETTE[index % len(PALETTE)]}"/>'
            f'<text x="{WIDTH - 162}" y="{y + 11}" font-size="12" fill="{INK}">{_esc(label)}</text>'
        )
    return "".join(parts)


def render_chart(spec: dict) -> Markup:
    kind = (spec or {}).get("type")
    if kind == "bar":
        body = _bar(spec)
    elif kind == "line":
        body = _line(spec)
    elif kind == "pie":
        body = _pie(spec)
    else:
        return Markup("")
    return Markup(
        f'<svg class="msg-chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        f'xmlns="http://www.w3.org/2000/svg">{body}</svg>'
    )
