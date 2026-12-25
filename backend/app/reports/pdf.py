"""PDF do relatório pronto: HTML de impressão (Jinja2, autoescape) → WeasyPrint.

- A4 no sentido e com as margens do relatório; cabeçalho e rodapé repetidos em todas as páginas
  (elementos “running” nas margens da página), “Página X de Y”, títulos das colunas repetidos,
  quebras de página e fichas uma por página.
- O espaço do cabeçalho e do rodapé é medido antes (uma renderização só deles): a margem da
  página cresce o quanto eles ocupam, e o corpo começa logo abaixo, sem sobrepor.
- As imagens vão embutidas (bytes da biblioteca da organização); nada é buscado na rede.
- No pé de toda página, depois do rodapé do relatório: “Gerado por Fulano em DD/MM/AAAA HH:MM”.
- Tabela mais larga que a página (muitas colunas): encolhe inteira, letra e espaços, até caber
  (como o “ajustar à largura” das planilhas) — uma segunda renderização, só quando precisa.
"""

import base64
from collections.abc import Mapping
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from weasyprint import HTML  # type: ignore[import-untyped]
from weasyprint.formatting_structure.boxes import (  # type: ignore[import-untyped]
    BlockBox,
    TableBox,
)
from weasyprint.urls import URLFetcher  # type: ignore[import-untyped]

from app.reports.rendered import RenderedReport

MM_PER_PX = 25.4 / 96  # WeasyPrint mede em px CSS (1/96 de polegada)
GAP_MM = 3.0  # entre o cabeçalho (ou o rodapé) e o corpo
MIN_TABLE_SCALE = 0.35  # o último recurso: letra pequena, mas nada sai da página


@cache
def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=select_autoescape(["html"], default=True),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    # Os gráficos (SVG desenhado em `charts.py`) entram como imagem embutida.
    env.globals["svg_uri"] = lambda svg: data_uri("image/svg+xml", svg.encode("utf-8"))
    env.globals["bar_width"] = _bar_width
    return env


def image_ids(report: RenderedReport) -> set[str]:
    """As imagens que o relatório usa (para buscar os bytes antes de gerar o PDF)."""
    found: set[str] = set()
    if report.page.watermark is not None:
        found.add(report.page.watermark.image_id)
    for block in [*report.header, *report.body, *report.footer]:
        if block.type == "image":
            found.add(block.image_id)
    return found


def embedded_only() -> Any:
    """O PDF só usa o que vem embutido (imagens em `data:`): nenhum endereço é buscado pelo
    servidor, nem que um texto do relatório tente apontar para um (defesa contra SSRF)."""
    return URLFetcher(allowed_protocols={"data"}, allow_redirects=False)


def data_uri(content_type: str, data: bytes) -> str:
    return f"data:{content_type};base64,{base64.b64encode(data).decode('ascii')}"


def _html(
    report: dict[str, Any],
    *,
    title: str,
    images: Mapping[str, str],
    margin: Mapping[str, float],
    stamp: str,
    measuring: list[dict[str, Any]] | None = None,
    measuring_stamp: bool = False,
) -> str:
    return (
        _environment()
        .get_template("print.html")
        .render(
            report=report,
            title=title,
            images=images,
            margin=margin,
            measuring=measuring,
            measuring_stamp=measuring_stamp,
            stamp=stamp,
        )
    )


def _height_mm(
    report: dict[str, Any],
    blocks: list[dict[str, Any]],
    images: Mapping[str, str],
    title: str,
    stamp: str,
    *,
    with_stamp: bool = False,
) -> float:
    """Altura que os blocos (e a linha “Gerado por”) ocupam na largura da página."""
    if not blocks and not with_stamp:
        return 0.0
    top, right, bottom, left = report["page"]["margins_mm"]
    margin = {"top": top, "right": right, "bottom": bottom, "left": left}
    html = _html(
        report,
        title=title,
        images=images,
        margin=margin,
        stamp=stamp,
        measuring=blocks,
        measuring_stamp=with_stamp,
    )
    document = HTML(string=html, url_fetcher=embedded_only()).render()
    start = end = None
    for page in document.pages:
        start = start or page.anchors.get("start")
        if "end" in page.anchors:
            end = page.anchors["end"]
            break
    if start is None or end is None or end[1] < start[1]:
        return 60.0  # não coube numa página: um limite razoável (o conteúdo é cortado)
    return float(end[1] - start[1]) * MM_PER_PX


def stamp_text(author: str, generated_at: str) -> str:
    """“Gerado por Ana em 30/09/2026 16:38” (`generated_at` em ISO, horário de Brasília)."""
    moment = datetime.fromisoformat(generated_at)
    return f"Gerado por {author} em {moment.strftime('%d/%m/%Y %H:%M')}"


def _number_tables(node: Any, tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Numera as tabelas de dados (`fit_id`), também as de dentro das fichas, e anota o maior
    valor de cada coluna com barra de dados (`bar_max`)."""
    if isinstance(node, dict):
        if node.get("type") == "data_table":
            node["fit_id"] = len(tables)
            node["fit_scale"] = None
            node["bar_max"] = _bar_max(node)
            tables.append(node)
        for value in node.values():
            _number_tables(value, tables)
    elif isinstance(node, list):
        for item in node:
            _number_tables(item, tables)
    return tables


def _number_of(cell: dict[str, Any]) -> float | None:
    value = cell.get("value")
    if isinstance(value, bool) or value is None:
        return None
    try:
        return abs(float(value))
    except (TypeError, ValueError):
        return None


def _bar_max(table: dict[str, Any]) -> list[float | None]:
    """O maior valor (absoluto) de cada coluna com barra de dados — a barra cheia."""
    marked = [bool(column.get("data_bar")) for column in table["columns"]]
    if not any(marked):
        return []
    biggest: list[float | None] = [None] * len(marked)

    def visit(items: list[dict[str, Any]]) -> None:
        for item in items:
            if item.get("type") != "row":
                visit(item.get("items", []))
                continue
            if item.get("total"):
                continue
            for index, cell in enumerate(item["cells"]):
                number = _number_of(cell) if marked[index] else None
                if number is not None:
                    biggest[index] = max(biggest[index] or 0.0, number)

    visit(table["items"])
    return biggest


def _bar_width(table: dict[str, Any], index: int, cell: dict[str, Any]) -> str | None:
    """A largura da barra (em % da célula), ou None."""
    biggest = table.get("bar_max") or []
    whole = biggest[index] if index < len(biggest) else None
    number = _number_of(cell)
    if not whole or number is None:
        return None
    return f"{number / whole * 100:.1f}"


def _overflows(document: Any) -> dict[int, float]:
    """Tabelas mais largas que o espaço delas: `fit_id` → quanto caberia (largura disponível ÷
    largura da tabela)."""
    found: dict[int, float] = {}

    def walk(box: Any, room: float) -> None:
        if isinstance(box, TableBox):
            key = box.element.get("data-fit") if box.element is not None else None
            width = box.margin_width()
            if key is not None and width > room + 0.5:
                found[int(key)] = min(found.get(int(key), 1.0), room / width)
            return
        if isinstance(box, BlockBox) and not getattr(box, "is_table_wrapper", False):
            room = box.width
        for child in getattr(box, "children", None) or []:
            walk(child, room)

    for page in document.pages:
        walk(page._page_box, page.width)
    return found


def render_pdf(report: RenderedReport, images: Mapping[str, str], title: str, author: str) -> bytes:
    """O PDF do relatório (CPU: chame fora do laço de eventos)."""
    data = report.model_dump(mode="json")
    tables = _number_tables(data, [])
    stamp = stamp_text(author, report.generated_at)
    header = _height_mm(data, data["header"], images, title, stamp)
    footer = _height_mm(data, data["footer"], images, title, stamp, with_stamp=True)
    top, right, bottom, left = data["page"]["margins_mm"]
    margin = {
        "top": top + (header + GAP_MM if header else 0),
        "right": right,
        "bottom": bottom + (footer + GAP_MM if footer else 0),
        "left": left,
    }
    html = _html(data, title=title, images=images, margin=margin, stamp=stamp)
    document = HTML(string=html, url_fetcher=embedded_only()).render()
    wide = _overflows(document)
    if wide:
        for key, room in wide.items():
            tables[key]["fit_scale"] = max(MIN_TABLE_SCALE, int(room * 0.99 * 1000) / 1000)
        html = _html(data, title=title, images=images, margin=margin, stamp=stamp)
        document = HTML(string=html, url_fetcher=embedded_only()).render()
    pdf: bytes = document.write_pdf()
    return pdf
