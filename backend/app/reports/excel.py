"""Excel do relatório pronto (XlsxWriter, gravando linha a linha), para trabalhar com os dados.

- Uma aba por tabela do relatório (o nome vem do título logo acima dela, “Resumo” na tabela de
  totais por grupo, ou o do relatório); com “uma página por grupo”, uma aba por grupo. Sem
  tabela, a primeira ficha: os campos que ela mostra viram as colunas.
- Linha 1: os nomes das colunas (fixa ao rolar, com filtro); depois, um registro por linha, com
  os agrupamentos como as primeiras colunas. Com muitas colunas, a primeira também fica fixa.
- Totais como fórmulas do Excel (`SUBTOTAL`): o subtotal de cada grupo logo depois dele (com o
  “+/−” do Excel para recolher) e o total geral no fim — e eles refazem a conta quando a pessoa
  filtra. Total que não dá para escrever como fórmula (média de médias, distintos) vai como
  valor ao lado do rótulo.
- Cores das regras de destaque e barras de dados como formatação condicional do próprio Excel
  (continuam valendo se a pessoa mudar os números); linhas alternadas, quando o relatório pede.
- Cada gráfico ganha uma aba: os valores de cada grupo e o gráfico do próprio Excel.
- Os valores vão com o tipo de verdade (número, data, hora), no formato pt-BR do relatório;
  CPF, CNPJ e textos vão como texto. Texto que começa com `=`, `+`, `-` ou `@` fica marcado
  como texto puro: o Excel nunca o trata como fórmula.
"""

import io
import re
from collections.abc import Iterator, Sequence
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

import xlsxwriter  # type: ignore[import-untyped]
from xlsxwriter.format import Format  # type: ignore[import-untyped]

from app.reports.rendered import (
    Cell,
    ChartOut,
    DataTableOut,
    GroupItem,
    HeadingOut,
    HighlightOut,
    RecordSectionOut,
    RenderedReport,
    RowItem,
    TableItem,
    TotalOut,
)

NUMBER_FORMATS = {
    "plain": "0",
    "integer": "#,##0",
    "decimal": "#,##0.00",
    "currency_brl": '"R$" #,##0.00;-"R$" #,##0.00',
    "percent": "0.00%",
    "date": "dd/mm/yyyy",
    "datetime": "dd/mm/yyyy hh:mm",
    "time": "hh:mm",
}
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
MAX_TEXT = 32_767  # limite de caracteres de uma célula do Excel
MAX_EXACT = 10**15  # acima disso o Excel perde dígitos: vai como texto
MIN_WIDTH, MAX_WIDTH = 8, 50


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _moment(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value).replace(tzinfo=None)
    except ValueError:
        return None


def typed(cell: Cell, fmt: str) -> int | float | date | time | str | None:
    """O valor da célula com o tipo de verdade para o formato (na dúvida, o texto da tela)."""
    if cell.value is None:
        return None
    if fmt in {"plain", "integer", "decimal", "currency_brl", "percent"}:
        number = _number(cell.value)
        if number is None or not number.is_finite() or abs(number) >= MAX_EXACT:
            return cell.text
        if fmt == "percent":
            return float(number / 100)  # 15,3 “por cento” → 0,153 com formato %
        if number == number.to_integral_value():
            return int(number)
        return float(number)
    if fmt in {"date", "datetime"}:
        return _moment(cell.value) or cell.text
    if fmt == "time":
        if isinstance(cell.value, str):
            try:
                return time.fromisoformat(cell.value).replace(tzinfo=None)
            except ValueError:
                moment = _moment(cell.value)
                return moment.time() if moment else cell.text
        return cell.text
    return cell.text


def exported_block(report: RenderedReport) -> DataTableOut | RecordSectionOut | None:
    """O primeiro bloco que vai para a planilha (ver `exported_blocks`)."""
    blocks = exported_blocks(report)
    return blocks[0] if blocks else None


def exported_blocks(report: RenderedReport) -> list[DataTableOut | RecordSectionOut]:
    """O que vai para a planilha: as tabelas (uma aba cada); sem tabela, a primeira ficha."""
    blocks = [*report.body, *report.header, *report.footer]
    tables: list[DataTableOut | RecordSectionOut] = [
        block for block in blocks if isinstance(block, DataTableOut)
    ]
    if tables:
        return tables
    records: list[DataTableOut | RecordSectionOut] = [
        block for block in blocks if isinstance(block, RecordSectionOut)
    ]
    return records[:1]


# As cores das regras de destaque (as mesmas da tela e do PDF).
TONES = {"red": "#B91C1C", "green": "#15803D", "amber": "#B45309", "blue": "#1D4ED8"}
BAR_COLOR = "#93C5FD"
BAND_FILL = "#F3F4F6"
HEAD_FILL = "#F1F5F9"
# SUBTOTAL do Excel (os números 10x ignoram as linhas escondidas pelo filtro).
SUBTOTAL = {"sum": 109, "avg": 101, "count": 103, "min": 105, "max": 104}
FREEZE_FIRST_COLUMN = 6  # a partir de quantas colunas a primeira também fica fixa
MAX_OUTLINE = 7  # níveis de “+/−” que o Excel aceita


def sheet_name(title: str) -> str:
    """Nome da aba: o do relatório, sem os caracteres que o Excel não aceita (até 31)."""
    name = re.sub(r"\s+", " ", re.sub(r"[\[\]:*?/\\]", " ", title)).strip(" '")[:31].strip()
    return name or "Relatório"


def _group_labels(items: Sequence[TableItem]) -> list[str]:
    labels: list[str] = []

    def visit(items: Sequence[TableItem]) -> None:
        for item in items:
            if isinstance(item, GroupItem):
                if len(labels) < item.level:
                    labels.append(item.label)
                visit(item.items)

    visit(items)
    return labels


def _column_letter(index: int) -> str:
    letter = ""
    number = index + 1
    while number:
        number, rest = divmod(number - 1, 26)
        letter = chr(65 + rest) + letter
    return letter


def _heading_text(block: Any) -> str | None:
    if isinstance(block, HeadingOut):
        text = "".join(run.text for run in block.content).strip()
        return text or None
    return None


def _sheet_titles(report: RenderedReport, title: str) -> dict[int, str]:
    """O nome de cada tabela (por `id`): o título logo acima dela; a de totais, “Resumo”; a
    primeira sem título, o nome do relatório; as outras, “Tabela N”."""
    names: dict[int, str] = {}
    previous: Any = None
    count = 0
    for block in report.body:
        if isinstance(block, DataTableOut):
            count += 1
            heading = _heading_text(previous)
            if heading and count > 1:
                names[id(block)] = heading
            elif block.summary and count > 1:
                names[id(block)] = "Resumo"
            else:
                names[id(block)] = title if count == 1 else f"Tabela {count}"
        previous = block
    return names


class _Book:
    """A planilha em construção: os formatos (criados uma vez) e os nomes de aba já usados."""

    def __init__(self, workbook: Any) -> None:
        self.workbook = workbook
        self.bold = workbook.add_format({"bold": True})
        self.head = workbook.add_format(
            {"bold": True, "bg_color": HEAD_FILL, "bottom": 1, "border_color": "#CBD5E1"}
        )
        self.literal = workbook.add_format({"quote_prefix": True})
        self.literal_bold = workbook.add_format({"quote_prefix": True, "bold": True})
        self.styles: dict[str, Format] = {
            fmt: workbook.add_format({"num_format": code}) for fmt, code in NUMBER_FORMATS.items()
        }
        self.bold_styles: dict[str, Format] = {
            fmt: workbook.add_format({"num_format": code, "bold": True})
            for fmt, code in NUMBER_FORMATS.items()
        }
        self.band = workbook.add_format({"bg_color": BAND_FILL})
        self._painted: dict[tuple[str | None, str], Format] = {}
        self._tones: dict[str, Format] = {}
        self._names: set[str] = set()

    def add_sheet(self, title: str) -> Any:
        """Uma aba com nome único (o Excel não diferencia maiúsculas)."""
        base = sheet_name(title)
        name, number = base, 2
        while name.casefold() in self._names:
            suffix = f" ({number})"
            name = f"{base[: 31 - len(suffix)]}{suffix}"
            number += 1
        self._names.add(name.casefold())
        return self.workbook.add_worksheet(name)

    def painted(self, fmt: str | None, tone: str) -> Format:
        """O formato do número com a cor da regra (fonte colorida e negrito)."""
        if (fmt, tone) not in self._painted:
            options: dict[str, Any] = {"font_color": TONES.get(tone, "#000000"), "bold": True}
            if fmt in NUMBER_FORMATS:
                options["num_format"] = NUMBER_FORMATS[fmt]
            self._painted[(fmt, tone)] = self.workbook.add_format(options)
        return self._painted[(fmt, tone)]

    def tone(self, tone: str) -> Format:
        """Só a cor (para a formatação condicional: o número continua no formato da célula)."""
        if tone not in self._tones:
            self._tones[tone] = self.workbook.add_format(
                {"font_color": TONES.get(tone, "#000000"), "bold": True}
            )
        return self._tones[tone]


class _Sheet:
    """Uma aba sendo escrita linha a linha (modo de pouca memória: sempre para baixo)."""

    def __init__(self, book: _Book, sheet: Any) -> None:
        self.book = book
        self.sheet = sheet
        self.widths: dict[int, int] = {}

    def text(self, row: int, col: int, value: str, style: Format | None = None) -> None:
        value = value[:MAX_TEXT]
        if value.startswith(FORMULA_START):
            style = self.book.literal_bold if style is self.book.bold else self.book.literal
        self.sheet.write_string(row, col, value, style)
        self.widths[col] = max(self.widths.get(col, 0), len(value))

    def value(
        self, row: int, col: int, cell: Cell, fmt: str, tone: str | None = None, bold: bool = False
    ) -> None:
        typed_value = typed(cell, fmt)
        if typed_value is None:
            return
        if isinstance(typed_value, str):
            style = self.book.painted(None, tone) if tone else (self.book.bold if bold else None)
            self.text(row, col, typed_value, style)
            return
        if tone:
            style = self.book.painted(fmt, tone)
        else:
            style = (self.book.bold_styles if bold else self.book.styles).get(fmt)
        if isinstance(typed_value, date | time):
            self.sheet.write_datetime(row, col, typed_value, style)
        else:
            self.sheet.write_number(row, col, typed_value, style)
        self.widths[col] = max(self.widths.get(col, 0), len(cell.text))

    def formula(self, row: int, col: int, formula: str, cell: Cell, fmt: str) -> None:
        """Fórmula com o resultado já calculado (quem não recalcula, como prévias, vê o valor)."""
        number = typed(cell, fmt)
        result = number if isinstance(number, int | float) else 0
        self.sheet.write_formula(row, col, formula, self.book.bold_styles.get(fmt), result)
        self.widths[col] = max(self.widths.get(col, 0), len(cell.text))

    def finish(self, header_row: int, last_row: int, columns: int) -> None:
        for col, size in self.widths.items():
            self.sheet.set_column(col, col, min(max(size + 2, MIN_WIDTH), MAX_WIDTH))
        if not columns:
            return
        self.sheet.freeze_panes(header_row + 1, 1 if columns >= FREEZE_FIRST_COLUMN else 0)
        self.sheet.autofilter(header_row, 0, max(last_row, header_row), columns - 1)


def _rule(highlight: HighlightOut, fmt: str, tone: Format) -> dict[str, Any] | None:
    """A regra de destaque como formatação condicional do Excel (ou None, se não der)."""
    operator, expected = highlight.operator, highlight.value
    base: dict[str, Any] = {"format": tone, "stop_if_true": True}
    if operator == "is_empty":
        return {**base, "type": "blanks"}
    if operator == "contains":
        return {**base, "type": "text", "criteria": "containing", "value": str(expected)}
    criteria = {
        "equals": "==",
        "not_equals": "!=",
        "greater_than": ">",
        "less_than": "<",
        "greater_or_equal": ">=",
        "less_or_equal": "<=",
        "between": "between",
    }[operator]
    values = expected if isinstance(expected, list) else [expected]
    if fmt in {"date", "datetime"}:
        try:
            days = [datetime.fromisoformat(str(v)[:10]) for v in values]
        except ValueError:
            return None
        if operator == "between":
            return {
                **base,
                "type": "date",
                "criteria": "between",
                "minimum": days[0],
                "maximum": days[1],
            }
        return {**base, "type": "date", "criteria": criteria, "value": days[0]}
    if fmt in {"plain", "integer", "decimal", "currency_brl", "percent"}:
        numbers = [_number(v) for v in values]
        if any(n is None for n in numbers):
            return None
        scale = Decimal(100) if fmt == "percent" else Decimal(1)
        scaled = [n / scale for n in numbers if n is not None]
        shown = [int(n) if n == n.to_integral_value() else float(n) for n in scaled]
        if operator == "between":
            return {
                **base,
                "type": "cell",
                "criteria": "between",
                "minimum": shown[0],
                "maximum": shown[1],
            }
        return {**base, "type": "cell", "criteria": criteria, "value": shown[0]}
    if operator in {"equals", "not_equals"} and isinstance(expected, str):
        quoted = '"' + expected.replace('"', '""') + '"'
        return {**base, "type": "cell", "criteria": criteria, "value": quoted}
    return None


def _subtotal(
    total: TotalOut, table: DataTableOut, offset: int, first: int, last: int, filled: int | None
) -> tuple[int, str] | None:
    """A coluna e a fórmula `SUBTOTAL` de um total (ou None: vai como valor ao lado do rótulo).
    `filled`: uma coluna sem nenhuma célula vazia — onde contar os registros."""
    keys = [column.key for column in table.columns]
    if total.fn == "count" and total.of is None and not table.summary:
        if filled is None or last < first:
            return None
        letter = _column_letter(offset + filled)
        return offset + filled, f"=SUBTOTAL(103,{letter}{first + 1}:{letter}{last + 1})"
    if table.summary:
        # Tabela de totais: a coluna é o próprio total de cada grupo.
        if total.key not in keys:
            return None
        function = {"sum": 109, "count": 109, "min": 105, "max": 104}.get(total.fn or "")
        col = offset + keys.index(total.key)
    else:
        if total.of is None or total.of not in keys:
            return None
        function = SUBTOTAL.get(total.fn or "")
        col = offset + keys.index(total.of)
    if function is None or last < first:
        return None
    letter = _column_letter(col)
    return col, f"=SUBTOTAL({function},{letter}{first + 1}:{letter}{last + 1})"


def _write_table(
    book: _Book,
    sheet: _Sheet,
    table: DataTableOut,
    items: Sequence[TableItem],
    totals: Sequence[TotalOut],
    totals_label: str,
) -> None:
    """Uma tabela numa aba: títulos, registros (com os grupos como colunas), subtotais e o
    total geral como fórmulas, cores, barras e linhas alternadas."""
    labels = _group_labels(items)
    offset = len(labels)
    titles = [*labels, *(column.title for column in table.columns)]
    for col, name in enumerate(titles):
        sheet.text(0, col, name, book.head)
    outline = any(isinstance(item, GroupItem) and item.subtotals for item in _all_groups(items))
    depth = min(offset, MAX_OUTLINE)
    filled = _filled_column(items, len(table.columns))
    row = 0
    painted_by_rule: set[int] = set()
    for index, column in enumerate(table.columns):
        if column.highlights and all(
            _rule(rule, column.format, book.tone(rule.tone)) for rule in column.highlights
        ):
            painted_by_rule.add(index)

    def write_row(item: RowItem, path: tuple[GroupItem, ...]) -> None:
        nonlocal row
        row += 1
        if outline:
            sheet.sheet.set_row(row, None, None, {"level": depth})
        for col, group in enumerate(path):
            if group.value.value is None:
                sheet.text(row, col, group.value.text)
            else:
                sheet.value(row, col, group.value, group.format)
        tones = item.tones or [None] * len(item.cells)
        for index, (cell, column, tone) in enumerate(
            zip(item.cells, table.columns, tones, strict=True)
        ):
            shown_tone = None if index in painted_by_rule else tone
            sheet.value(row, offset + index, cell, column.format, shown_tone, bold=item.total)

    def write_totals(
        label: str, values: Sequence[TotalOut], first: int, last: int, level: int | None
    ) -> None:
        nonlocal row
        row += 1
        if outline and level is not None:
            sheet.sheet.set_row(row, None, None, {"level": level})
        used: set[int] = set()
        loose: list[str] = []
        for total in values:
            found = _subtotal(total, table, offset, first, last, filled)
            if found is None or found[0] in used:
                loose.append(f"{total.label}: {total.cell.text}")
                continue
            used.add(found[0])
            sheet.formula(row, found[0], found[1], total.cell, total.format)
        place = next((col for col in range(len(titles)) if col not in used), None)
        if place is not None:
            sheet.text(row, place, " · ".join([label, *loose]), book.bold)

    def walk(chunk: Sequence[TableItem], path: tuple[GroupItem, ...]) -> None:
        for item in chunk:
            if isinstance(item, RowItem):
                write_row(item, path)
                continue
            first = row + 1
            walk(item.items, (*path, item))
            if item.subtotals:
                level = min(item.level - 1, MAX_OUTLINE)
                write_totals(f"Subtotal de {item.value.text}", item.subtotals, first, row, level)

    walk(items, ())
    last_body = row
    for index, column in enumerate(table.columns):
        col = offset + index
        if last_body < 1:
            break
        if index in painted_by_rule:
            for rule in column.highlights:
                options = _rule(rule, column.format, book.tone(rule.tone))
                if options:
                    sheet.sheet.conditional_format(1, col, last_body, col, options)
        if column.data_bar:
            sheet.sheet.conditional_format(
                1,
                col,
                last_body,
                col,
                {"type": "data_bar", "bar_color": BAR_COLOR, "bar_solid": True},
            )
    if table.style.striped and last_body >= 1:
        last_col = _column_letter(len(titles) - 1)
        sheet.sheet.conditional_format(
            f"A2:{last_col}{last_body + 1}",
            {"type": "formula", "criteria": "=MOD(ROW(),2)=1", "format": book.band},
        )
    if totals:
        write_totals(totals_label, totals, 1, last_body, 0)
    if outline:
        sheet.sheet.outline_settings(True, False, True, False)
    sheet.finish(0, last_body, len(titles))


def _filled_column(items: Sequence[TableItem], width: int) -> int | None:
    """A primeira coluna preenchida em todos os registros (para contar com `SUBTOTAL`)."""
    candidates = set(range(width))
    for item in _all_rows(items):
        candidates = {index for index in candidates if item.cells[index].text}
        if not candidates:
            return None
    return min(candidates) if candidates else None


def _all_rows(items: Sequence[TableItem]) -> Iterator[RowItem]:
    for item in items:
        if isinstance(item, RowItem):
            yield item
        else:
            yield from _all_rows(item.items)


def _all_groups(items: Sequence[TableItem]) -> Iterator[GroupItem]:
    for item in items:
        if isinstance(item, GroupItem):
            yield item
            yield from _all_groups(item.items)


def _write_records(book: _Book, sheet: _Sheet, block: RecordSectionOut) -> None:
    """Ficha sem tabela: os campos que ela mostra viram as colunas, um registro por linha."""
    for col, column in enumerate(block.columns):
        sheet.text(0, col, column.title, book.head)
    row = 0
    for row, record in enumerate(block.records, start=1):
        for col, (cell, column) in enumerate(zip(record.cells, block.columns, strict=True)):
            sheet.value(row, col, cell, column.format)
    sheet.finish(0, row, len(block.columns))


def render_excel(report: RenderedReport, title: str) -> bytes:
    """A planilha do relatório (CPU: chame fora do laço de eventos). Sem tabela nem ficha,
    uma planilha vazia (quem chama avisa antes)."""
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {"constant_memory": True, "remove_timezone": True})
    book = _Book(workbook)
    names = _sheet_titles(report, title)
    blocks = exported_blocks(report)
    for block in blocks:
        if isinstance(block, RecordSectionOut):
            _write_records(book, _Sheet(book, book.add_sheet(title)), block)
            continue
        name = names.get(id(block), title)
        groups = [item for item in block.items if isinstance(item, GroupItem)]
        if block.page_per_group and groups:
            # Uma aba por grupo do primeiro nível: os registros dele e o total dele.
            for group in groups:
                sheet = _Sheet(book, book.add_sheet(group.value.text))
                _write_table(book, sheet, block, group.items, group.subtotals, "Total")
            continue
        _write_table(
            book,
            _Sheet(book, book.add_sheet(name)),
            block,
            block.items,
            block.totals,
            "Total geral",
        )
    if not blocks:
        book.add_sheet(title)
    charts = [b for b in [*report.body, *report.header, *report.footer] if isinstance(b, ChartOut)]
    for number, chart in enumerate(charts[:MAX_CHART_SHEETS], start=1):
        _chart_sheet(book, chart, number)
    workbook.close()
    return output.getvalue()


MAX_CHART_SHEETS = 10
CHART_TYPES = {"bar": "bar", "column": "column", "pie": "pie", "line": "line"}


def _chart_sheet(book: _Book, chart: ChartOut, number: int) -> None:
    """Aba “Gráfico N”: grupo e valor (como número de verdade) e o gráfico do Excel ao lado."""
    workbook, bold, styles, literal = book.workbook, book.bold, book.styles, book.literal
    sheet = book.add_sheet(f"Gráfico {number} {chart.title or ''}")
    sheet.write_string(0, 0, chart.group_label[:MAX_TEXT], bold)
    sheet.write_string(0, 1, chart.value_label[:MAX_TEXT], bold)
    style = styles.get(chart.format)
    for row, point in enumerate(chart.points, start=1):
        label = point.label[:MAX_TEXT]
        sheet.write_string(row, 0, label, literal if label.startswith(FORMULA_START) else None)
        if point.value is not None:
            sheet.write_number(row, 1, point.value, style)
    sheet.set_column(0, 0, min(max(max((len(p.label) for p in chart.points), default=8), 12), 40))
    sheet.set_column(1, 1, 16)
    if not chart.points:
        return
    drawn = workbook.add_chart({"type": CHART_TYPES[chart.kind]})
    last = len(chart.points)
    name = sheet.get_name().replace("'", "''")
    drawn.add_series(
        {
            "name": chart.value_label,
            "categories": f"='{name}'!$A$2:$A${last + 1}",
            "values": f"='{name}'!$B$2:$B${last + 1}",
            "data_labels": {"value": chart.show_values},
        }
    )
    drawn.set_title({"name": chart.title or f"{chart.value_label} por {chart.group_label}"})
    if chart.kind != "pie":
        drawn.set_legend({"none": True})
    drawn.set_size({"width": 720, "height": 420})
    sheet.insert_chart(1, 3, drawn)
