"""Os gráficos do relatório desenhados em SVG — o mesmo desenho na tela e no PDF.

Recebe o gráfico pronto (pontos já na ordem, com o valor para desenhar e o texto formatado) e
devolve o SVG. Todo texto (nomes de grupos vêm do banco) é escapado: o SVG só tem formas e
texto, sem scripts nem endereços externos — a tela o mostra como imagem (`<img>`), e o PDF
também (embutido em `data:`).
"""

import math
from collections.abc import Sequence
from html import escape

from app.reports.rendered import ChartOut, ChartPointOut

WIDTH = 640
FONT = "Liberation Sans, DejaVu Sans, Arial, Helvetica, sans-serif"
INK = "#0f172a"
MUTED = "#64748b"
GRID = "#e2e8f0"
MAIN = "#00867f"  # o verde-azulado da marca, um tom mais escuro (brand-600)
# Fatias da pizza: cores bem diferentes entre si (a 10ª, cinza, costuma ser “Outros”).
PALETTE = (
    MAIN,
    "#1d4ed8",
    "#ca8a04",
    "#dc2626",
    "#7c3aed",
    "#16a34a",
    "#db2777",
    "#ea580c",
    "#334155",
    "#94a3b8",
)
CHAR_PX = 6.2  # largura média de um caractere a 11 px


def _short(text: str, limit: int) -> str:
    limit = max(limit, 2)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") if not value.is_integer() else str(int(value))


def _text(
    x: float,
    y: float,
    text: str,
    *,
    anchor: str = "start",
    size: int = 11,
    fill: str = INK,
    bold: bool = False,
    rotate: float | None = None,
    halo: bool = False,
) -> str:
    extra = ' font-weight="bold"' if bold else ""
    if halo:  # contorno branco: o número não se mistura com a linha
        extra += ' stroke="#ffffff" stroke-width="3" paint-order="stroke"'
    if rotate is not None:
        extra += f' transform="rotate({_number(rotate)} {_number(x)} {_number(y)})"'
    return (
        f'<text x="{_number(x)}" y="{_number(y)}" text-anchor="{anchor}" font-size="{size}" '
        f'fill="{fill}"{extra}>{escape(text)}</text>'
    )


def _rect(x: float, y: float, w: float, h: float, fill: str) -> str:
    return (
        f'<rect x="{_number(x)}" y="{_number(y)}" width="{_number(max(w, 0))}" '
        f'height="{_number(max(h, 0))}" fill="{fill}" rx="2"/>'
    )


def _line(x1: float, y1: float, x2: float, y2: float, stroke: str = GRID) -> str:
    return (
        f'<line x1="{_number(x1)}" y1="{_number(y1)}" x2="{_number(x2)}" y2="{_number(y2)}" '
        f'stroke="{stroke}" stroke-width="1"/>'
    )


def _svg(height: float, parts: Sequence[str], label: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {_number(height)}" '
        f'width="{WIDTH}" height="{_number(height)}" font-family="{FONT}" role="img" '
        f'aria-label="{escape(label)}"><rect width="100%" height="100%" fill="#ffffff"/>'
        + "".join(parts)
        + "</svg>"
    )


def _axis_text(value: float) -> str:
    """Número curto do eixo, em pt-BR (1.500; 2,5)."""
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", ".")
    return f"{value:,.1f}".replace(",", "§").replace(".", ",").replace("§", ".")


def _ticks(values: Sequence[float]) -> list[float]:
    """Marcas “redondas” do eixo, do menor (ou zero) ao maior (ou zero)."""
    low, high = min([0.0, *values]), max([0.0, *values])
    if high == low:
        high = low + 1
    raw = (high - low) / 4
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    start = math.floor(low / step) * step
    end = math.ceil(high / step) * step
    count = round((end - start) / step)
    return [start + i * step for i in range(count + 1)]


def chart_svg(chart: ChartOut) -> str:
    label = chart.title or f"{chart.value_label} por {chart.group_label}"
    parts: list[str] = []
    top = 8.0
    if chart.title:
        parts.append(_text(0, 18, _short(chart.title, 90), size=14, bold=True))
        top = 32.0
    points = [p for p in chart.points if p.value is not None]
    if not points:
        parts.append(_text(0, top + 16, "Nenhum dado para o gráfico.", fill=MUTED))
        return _svg(top + 32, parts, label)
    if chart.kind == "pie":
        height = _pie(parts, points, top, chart.show_values)
    elif chart.kind == "bar":
        height = _bars(parts, points, top, chart.show_values)
    else:
        height = _columns(parts, points, top, chart.show_values, line=chart.kind == "line")
    return _svg(height, parts, label)


def _columns(
    parts: list[str], points: list[ChartPointOut], top: float, show: bool, *, line: bool
) -> float:
    """Colunas em pé (ou linha): eixo de valores à esquerda, grupos embaixo."""
    values = [p.value or 0.0 for p in points]
    ticks = _ticks(values)
    low, high = ticks[0], ticks[-1]
    left = max(40.0, max(len(_axis_text(t)) for t in ticks) * CHAR_PX + 12)
    plot_w = WIDTH - left - 12
    slot = plot_w / len(points)
    longest = max(len(p.label) for p in points)
    flat = longest * CHAR_PX <= slot - 4
    bottom = 24.0 if flat else min(110.0, 16 + min(longest, 22) * CHAR_PX * 0.7)
    plot_top = top + (16 if show else 6)
    plot_h = 220.0
    height = plot_top + plot_h + bottom

    def y_of(value: float) -> float:
        return plot_top + plot_h - (value - low) / (high - low) * plot_h

    for tick in ticks:
        y = y_of(tick)
        parts.append(_line(left, y, WIDTH - 12, y, INK if tick == 0 else GRID))
        parts.append(_text(left - 6, y + 4, _axis_text(tick), anchor="end", size=10, fill=MUTED))
    zero = y_of(min(max(0.0, low), high))
    size = 10 if slot >= 34 else 8
    centers = [left + slot * (i + 0.5) for i in range(len(points))]
    if line:
        path = " ".join(
            f"{_number(x)},{_number(y_of(v))}" for x, v in zip(centers, values, strict=True)
        )
        parts.append(
            f'<polyline points="{path}" fill="none" stroke="{MAIN}" stroke-width="2.5" '
            'stroke-linejoin="round"/>'
        )
    for point, x, value in zip(points, centers, values, strict=True):
        y = y_of(value)
        if line:
            parts.append(f'<circle cx="{_number(x)}" cy="{_number(y)}" r="3.5" fill="{MAIN}"/>')
        else:
            width = min(slot * 0.7, 64)
            parts.append(_rect(x - width / 2, min(y, zero), width, abs(zero - y), MAIN))
        if show:
            above = y - (9 if line else 5) if value >= 0 or line else y + size + 3
            parts.append(_text(x, above, point.text, anchor="middle", size=size, halo=line))
        base = plot_top + plot_h
        if flat:
            parts.append(_text(x, base + 16, point.label, anchor="middle", size=10, fill=MUTED))
        else:
            parts.append(
                _text(
                    x + 3,
                    base + 12,
                    _short(point.label, 22),
                    anchor="end",
                    size=10,
                    fill=MUTED,
                    rotate=-40,
                )
            )
    return height


def _bars(parts: list[str], points: list[ChartPointOut], top: float, show: bool) -> float:
    """Barras deitadas: um grupo por linha, o nome à esquerda e o valor no fim da barra."""
    values = [p.value or 0.0 for p in points]
    low, high = min(0.0, *values), max(0.0, *values)
    if high == low:
        high = low + 1
    label_w = min(220.0, max(len(p.label) for p in points) * CHAR_PX + 8)
    value_w = (max(len(p.text) for p in points) * CHAR_PX + 10) if show else 8
    start, end = label_w + 8, WIDTH - value_w
    row = 26.0

    def x_of(value: float) -> float:
        return start + (value - low) / (high - low) * (end - start)

    zero = x_of(0.0)
    for index, (point, value) in enumerate(zip(points, values, strict=True)):
        y = top + index * row
        parts.append(
            _text(label_w, y + 17, _short(point.label, int(label_w / CHAR_PX)), anchor="end")
        )
        x = x_of(value)
        parts.append(_rect(min(x, zero), y + 5, abs(x - zero), row - 10, MAIN))
        if show:
            parts.append(_text(max(x, zero) + 5, y + 17, point.text, size=10))
    parts.append(_line(zero, top, zero, top + row * len(points), INK))
    return top + row * len(points) + 6


def _pie(parts: list[str], points: list[ChartPointOut], top: float, show: bool) -> float:
    """Pizza à esquerda, legenda à direita (com o valor e o percentual de cada fatia)."""
    slices = [(p, p.value or 0.0) for p in points if (p.value or 0.0) > 0]
    whole = sum(value for _, value in slices)
    radius = 110.0
    height = max(top + radius * 2 + 16, top + 22 * len(points) + 16)
    cx, cy = radius + 20, top + radius + 8
    angle = -math.pi / 2
    colors = {id(p): PALETTE[i % len(PALETTE)] for i, (p, _) in enumerate(slices)}
    for point, value in slices:
        color = colors[id(point)]
        if len(slices) == 1:
            parts.append(
                f'<circle cx="{_number(cx)}" cy="{_number(cy)}" r="{_number(radius)}" '
                f'fill="{color}"/>'
            )
            break
        sweep = value / whole * 2 * math.pi
        x1, y1 = cx + radius * math.cos(angle), cy + radius * math.sin(angle)
        angle += sweep
        x2, y2 = cx + radius * math.cos(angle), cy + radius * math.sin(angle)
        large = 1 if sweep > math.pi else 0
        parts.append(
            f'<path d="M{_number(cx)},{_number(cy)} L{_number(x1)},{_number(y1)} '
            f'A{_number(radius)},{_number(radius)} 0 {large} 1 {_number(x2)},{_number(y2)} Z" '
            f'fill="{color}" stroke="#ffffff" stroke-width="1.5"/>'
        )
    legend_x = cx + radius + 30
    for index, point in enumerate(points):
        y = top + 8 + index * 22
        value = point.value or 0.0
        color = colors.get(id(point), GRID)
        parts.append(_rect(legend_x, y, 12, 12, color))
        text = _short(point.label, 30)
        if show:
            share = value / whole * 100 if whole and value > 0 else 0.0
            percent = f"{share:.1f}".replace(".", ",")
            text = f"{text} — {point.text} ({percent}%)"
        parts.append(_text(legend_x + 18, y + 10, _short(text, 60), size=11))
    return height
