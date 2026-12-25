"""Report Engine: linhas e totais (motor de consultas) + documento → relatório pronto.

Monta grupos (em vários níveis) com cabeçalho e subtotal, total geral, fichas por registro e
textos com valores preenchidos, tudo formatado em pt-BR. Não fala com banco nenhum: recebe os
resultados já buscados, então o mesmo código serve à pré-visualização, ao PDF e ao Excel.
"""

import contextlib
import functools
import itertools
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.query_engine.compiler import AggregateColumn, CompiledDataset, OutputColumn
from app.query_engine.execute import DatasetRows
from app.query_engine.service import json_value
from app.reports.charts import chart_svg
from app.reports.definition import (
    MAX_CHART_ITEMS,
    AggregateInline,
    ChartBlock,
    CurrentDateInline,
    DataTableBlock,
    FieldInline,
    HeadingBlock,
    Highlight,
    ImageBlock,
    PageBreakBlock,
    PageNumberBlock,
    ParagraphBlock,
    Parameter,
    ParameterInline,
    RecordSectionBlock,
    ReportDefinition,
    ShareColumn,
    TextInline,
)
from app.reports.formatting import aggregate_format, default_format, format_value
from app.reports.rendered import (
    BlockOut,
    Cell,
    ChartOut,
    ChartPointOut,
    ColumnOut,
    DataTableOut,
    GroupItem,
    HeadingOut,
    HighlightOut,
    ImageOut,
    PageBreakOut,
    PageNumberOut,
    PageOut,
    ParagraphOut,
    ParameterValueOut,
    RecordBlock,
    RecordOut,
    RecordSectionOut,
    RenderedReport,
    RowItem,
    Run,
    TableItem,
    TableStyleOut,
    TotalOut,
    WatermarkOut,
)

BLANK_GROUP = "(em branco)"
MAX_PIVOT_COLUMNS = 40  # colunas da matriz (o resto é avisado)
# Pizza com mais fatias que isto: as menores viram “Outros” (quantidades e somas).
PIE_MAX = 10
_OTHERS = object()
EMPTY = "Nenhum registro encontrado."
_NUMERIC = {"integer", "decimal"}


@dataclass(frozen=True)
class DatasetResult:
    compiled: CompiledDataset
    rows: DatasetRows

    def column(self, key: str) -> tuple[int, OutputColumn]:
        for index, column in enumerate(self.compiled.columns):
            if column.key == key:
                return index, column
        raise KeyError(key)

    def report_total(self, key: str) -> tuple[Any, AggregateColumn]:
        for index, aggregate in enumerate(self.compiled.report_aggregates):
            if aggregate.key == key and self.rows.report_totals is not None:
                return self.rows.report_totals[index], aggregate
        raise KeyError(key)


def _cell(value: Any, fmt: str | None, kind: str | None) -> Cell:
    return Cell(text=format_value(value, fmt, kind), value=json_value(value))


def _fast[M: BaseModel](cls: type[M], **fields: Any) -> M:
    """O modelo sem validar de novo (os valores já vêm prontos daqui): relatórios grandes têm
    centenas de milhares de células, e a validação seria a maior parte do tempo."""
    obj = cls.__new__(cls)
    object.__setattr__(obj, "__dict__", fields)
    object.__setattr__(obj, "__pydantic_fields_set__", set(fields))
    object.__setattr__(obj, "__pydantic_extra__", None)
    object.__setattr__(obj, "__pydantic_private__", None)
    return obj


class _Cells:
    """As células de uma coluna, com o texto de cada valor formatado uma vez só (nomes, eventos,
    datas e situações se repetem muito). Sem `with_values` (a tela e o PDF só usam o texto; o
    Excel usa o valor original), a mesma célula serve para todas as linhas com o mesmo valor."""

    def __init__(self, fmt: str | None, kind: str | None, with_values: bool) -> None:
        self.fmt, self.kind, self.with_values = fmt, kind, with_values
        self.known: dict[tuple[type, Any], Cell] = {}

    def __call__(self, value: Any) -> Cell:
        key = (type(value), value)  # True ≠ 1 aqui
        try:
            cell = self.known.get(key)
        except TypeError:  # valor que não serve de chave (lista)
            return _cell(value, self.fmt, self.kind)
        if cell is None:
            cell = _fast(Cell, text=format_value(value, self.fmt, self.kind), value=None)
            self.known[key] = cell
        if self.with_values:
            return _fast(Cell, text=cell.text, value=json_value(value))
        return cell


def _aggregate_format(aggregate: AggregateColumn) -> str:
    return aggregate.format or aggregate_format(aggregate.fn, aggregate.kind)


def _aggregate_cell(value: Any, aggregate: AggregateColumn, fmt: str | None = None) -> Cell:
    return _cell(value, fmt or _aggregate_format(aggregate), aggregate.kind)


def _total(key: str, value: Any, aggregate: AggregateColumn) -> TotalOut:
    return TotalOut(
        key=key,
        label=aggregate.label,
        cell=_aggregate_cell(value, aggregate),
        format=_aggregate_format(aggregate),
        fn=aggregate.fn,
        of=aggregate.of,
    )


def _aggregate(fn: str, values: list[Any], rows: int) -> Any:
    """O total calculado aqui, sobre o que aparece (“só os N primeiros”): as mesmas regras do
    banco — vazios não contam; média com 6 casas."""
    present = [value for value in values if value is not None]
    if fn == "count":
        return rows if not values else len(present)
    if fn == "count_distinct":
        return len(set(present))
    if not present:
        return None
    if fn == "sum":
        return sum(present)
    if fn == "avg":
        average = sum(Decimal(str(v)) for v in present) / len(present)
        return round(average, 6)
    return min(present) if fn == "min" else max(present)


def _tone(value: Any, rules: Sequence[Highlight], kind: str | None) -> str | None:
    """A cor da célula: a da primeira regra que vale para o valor (“acima de 10 mil”)."""
    for rule in rules:
        if rule.operator == "is_empty":
            if value is None or value == "":
                return rule.tone
            continue
        if value is None:
            continue
        if rule.operator == "contains":
            if str(rule.value).casefold() in str(value).casefold():
                return rule.tone
            continue
        expected: Any = rule.value
        if kind in {"date", "datetime"}:
            moment = value.date() if isinstance(value, datetime) else value
            days: Any = (
                [date.fromisoformat(str(v)[:10]) for v in expected]
                if isinstance(expected, list)
                else date.fromisoformat(str(expected)[:10])
            )
            if _passes_value(moment, rule.operator, days):
                return rule.tone
        elif _passes(value, rule.operator, expected):
            return rule.tone
    return None


def _passes_value(value: Any, operator: str, expected: Any) -> bool:
    if operator == "between":
        low, high = expected
        return bool(low <= value <= high)
    return bool(
        {
            "equals": value == expected,
            "not_equals": value != expected,
            "greater_than": value > expected,
            "less_than": value < expected,
            "greater_or_equal": value >= expected,
            "less_or_equal": value <= expected,
        }[operator]
    )


def _combine(fn: str, values: Sequence[Any]) -> Any:
    """O total de vários totais: somas e contagens se somam; o menor e o maior se comparam;
    média e “distintos” não saem dos totais (ficam vazios)."""
    present = [value for value in values if value is not None]
    if fn in {"count", "sum"}:
        return sum(present) if present else None
    if fn in {"min", "max"} and present:
        return min(present) if fn == "min" else max(present)
    return None


def _change(before: Any, after: Any) -> Decimal | None:
    """A variação em % de `before` para `after` (sem o anterior, ou com zero, vazio)."""
    if before is None or after is None or Decimal(str(before)) == 0:
        return None
    first, second = Decimal(str(before)), Decimal(str(after))
    return round((second - first) / abs(first) * 100, 2)


def _percent(part: Any, whole: Any) -> Decimal | None:
    """A parte sobre o todo, em % com 2 casas (15,3 = 15,3%); sem total, vazio."""
    if part is None or whole is None or Decimal(str(whole)) == 0:
        return None
    return round(Decimal(str(part)) / Decimal(str(whole)) * 100, 2)


def _aggregate_column(result: DatasetResult, key: str) -> AggregateColumn:
    for aggregate in (*result.compiled.group_aggregates, *result.compiled.report_aggregates):
        if aggregate.key == key:
            return aggregate
    raise KeyError(key)


def _share_column(share: ShareColumn, aggregate: AggregateColumn, bar: bool) -> ColumnOut:
    where = "do grupo" if share.within == "group" else "do total"
    return ColumnOut(
        key=share.key,
        title=share.label or f"% {where}",
        align="right",
        width_pct=None,
        format="percent",
        data_bar=bar,
    )


def _highlight(rule: Highlight) -> HighlightOut:
    return HighlightOut(operator=rule.operator, value=rule.value, tone=rule.tone)


def _passes(value: Any, operator: str, expected: Any) -> bool:
    """O total do grupo atende à condição (“média acima de 5 mil”)? Vazio nunca atende."""
    if value is None:
        return False

    def same_type(item: Any) -> Any:
        if isinstance(value, Decimal | int | float) and not isinstance(item, str):
            return Decimal(str(item))
        return str(item) if not isinstance(value, Decimal | int | float) else item

    number = Decimal(str(value)) if isinstance(value, Decimal | int | float) else str(value)
    if operator == "between":
        low, high = (same_type(item) for item in expected)
        return bool(low <= number <= high)
    target = same_type(expected)
    return bool(
        {
            "equals": number == target,
            "not_equals": number != target,
            "greater_than": number > target,
            "less_than": number < target,
            "greater_or_equal": number >= target,
            "less_or_equal": number <= target,
        }[operator]
    )


def _group_order(value: Any) -> Any:
    """Ordem dos grupos na tabela de totais: texto em ordem alfabética brasileira (sem acento e
    sem diferença de maiúsculas, como no banco); o resto, pelo próprio valor."""
    if isinstance(value, str):
        plain = unicodedata.normalize("NFD", value.casefold())
        return "".join(char for char in plain if not unicodedata.combining(char))
    return value


def _count(number: int) -> str:
    return format_value(number, "integer")


def _notice(result: DatasetResult, *, grouped: bool, with_totals: bool) -> str | None:
    if not result.rows.truncated:
        return None
    text = (
        f"Mostrando {_count(len(result.rows.rows))} de {_count(result.rows.total_rows)} registros."
    )
    if grouped:
        text += (
            " O último grupo pode aparecer incompleto; os subtotais e o total contam todos os"
            " registros."
        )
    elif with_totals:
        text += " O total conta todos os registros."
    return text


class ReportBuilder:
    def __init__(
        self,
        definition: ReportDefinition,
        results: Mapping[str, DatasetResult],
        values: Mapping[str, Any],
        now: datetime,
        *,
        record_fields: bool = False,
        with_values: bool = True,
    ) -> None:
        self.definition = definition
        self.record_fields = record_fields
        self.with_values = with_values
        self.results = results
        self.values = values
        self.now = now
        self.parameters = {parameter.key: parameter for parameter in definition.data.parameters}

    def build(self) -> RenderedReport:
        layout, page = self.definition.layout, self.definition.page
        return RenderedReport(
            generated_at=self.now.isoformat(timespec="seconds"),
            page=PageOut(
                size=page.size,
                output=page.output,
                orientation=page.orientation,
                margins_mm=page.margins_mm,
                font_size=page.font_size,
                watermark=WatermarkOut(
                    image_id=str(page.watermark.image_id),
                    opacity_pct=page.watermark.opacity_pct,
                    width_pct=page.watermark.width_pct,
                )
                if page.watermark
                else None,
            ),
            parameters=[
                ParameterValueOut(
                    key=parameter.key,
                    label=parameter.label,
                    text=self._parameter_text(parameter, None),
                    value=json_value(self.values.get(parameter.key)),
                )
                for parameter in self.definition.data.parameters
            ],
            header=self._blocks(layout.header),
            body=self._blocks(layout.body),
            footer=self._blocks(layout.footer),
        )

    # --- Blocos -------------------------------------------------------------------------------

    def _blocks(self, blocks: Iterable[Any]) -> list[BlockOut]:
        out: list[BlockOut] = []
        for block in blocks:
            if isinstance(block, DataTableBlock):
                out.append(self._table(block))
            elif isinstance(block, RecordSectionBlock):
                out.append(self._records(block))
            elif isinstance(block, ChartBlock):
                out.append(self._chart(block))
            elif isinstance(block, PageNumberBlock):
                out.append(PageNumberOut(align=block.align))
            elif isinstance(block, ImageBlock):
                out.append(
                    ImageOut(
                        image_id=str(block.image_id),
                        width_pct=block.width_pct,
                        align=block.align,
                        alt=block.alt,
                    )
                )
            else:
                out.append(self._text_block(block, None))
        return out

    def _text_block(
        self, block: Any, record: tuple[DatasetResult, Sequence[Any]] | None
    ) -> RecordBlock:
        if isinstance(block, HeadingBlock):
            return HeadingOut(
                level=block.level, align=block.align, content=self._runs(block.content, record)
            )
        if isinstance(block, ParagraphBlock):
            return ParagraphOut(align=block.align, content=self._runs(block.content, record))
        if isinstance(block, PageBreakBlock):
            return PageBreakOut()
        raise TypeError(type(block).__name__)

    def _runs(
        self, content: Iterable[Any], record: tuple[DatasetResult, Sequence[Any]] | None
    ) -> list[Run]:
        runs: list[Run] = []
        for inline in content:
            if isinstance(inline, TextInline):
                runs.append(Run(text=inline.text, marks=list(inline.marks)))
            elif isinstance(inline, FieldInline) and record is not None:
                result, row = record
                index, column = result.column(inline.key)
                fmt = inline.format or column.format
                runs.append(Run(text=format_value(row[index], fmt, column.kind)))
            elif isinstance(inline, AggregateInline):
                value, aggregate = self.results[inline.dataset].report_total(inline.key)
                runs.append(Run(text=_aggregate_cell(value, aggregate, inline.format).text))
            elif isinstance(inline, ParameterInline):
                runs.append(
                    Run(text=self._parameter_text(self.parameters[inline.key], inline.format))
                )
            elif isinstance(inline, CurrentDateInline):
                fmt = inline.format
                value = self.now.replace(tzinfo=None) if fmt == "datetime" else self.now.date()
                runs.append(Run(text=format_value(value, fmt)))
        return runs

    def _parameter_text(self, parameter: Parameter, fmt: str | None) -> str:
        value = self.values.get(parameter.key)
        if value is None:
            return ""
        labels = {option.value: option.label for option in parameter.options or []}
        items = value if isinstance(value, list) else [value]
        texts = [labels.get(item) or format_value(item, fmt, parameter.type) for item in items]
        return ", ".join(texts)

    # --- Tabela de dados ----------------------------------------------------------------------

    def _table(self, block: DataTableBlock) -> DataTableOut:
        if block.summary and block.pivot:
            return self._pivot(block)
        if block.summary:
            return self._summary(block)
        result = self.results[block.dataset]
        columns: list[ColumnOut] = []
        cells: list[tuple[int, str | None, str | None]] = []  # (índice na linha, formato, tipo)
        for column in block.columns:
            index, output = result.column(column.key)
            numeric = output.kind in _NUMERIC
            fmt = column.format or output.format or default_format(output.kind)
            columns.append(
                ColumnOut(
                    key=column.key,
                    title=column.title or output.label,
                    align=column.align or ("right" if numeric else "left"),
                    width_pct=column.width_pct,
                    format=fmt,
                    highlights=[_highlight(rule) for rule in column.highlights],
                    data_bar=column.key in block.bars,
                )
            )
            cells.append((index, fmt, output.kind))

        makers = [(index, _Cells(fmt, kind, self.with_values)) for index, fmt, kind in cells]
        # Cor conforme o valor: por coluna, a primeira regra que valer.
        painters = [
            (index, column.highlights, kind)
            for column, (index, _, kind) in zip(block.columns, cells, strict=True)
        ]
        painted = any(rules for _, rules, _ in painters)

        rows = result.rows.rows
        group_keys = list(result.compiled.group_keys)
        top = block.top is not None
        if top:
            # Só os N primeiros: os totais contam só eles (calculados aqui).
            rows = rows[: block.top]
            levels = self._visible_group_totals(result, rows, group_keys)
        else:
            levels = self._group_totals(result)

        # Percentual do total (“% do salário no departamento”): a parte da linha sobre o total
        # do grupo ou do relatório — os mesmos totais que a tabela mostra.
        shares: list[tuple[ShareColumn, AggregateColumn, int | None, Any]] = []
        for share in block.shares:
            aggregate = _aggregate_column(result, share.total)
            part_index = result.column(aggregate.of)[0] if aggregate.of else None
            whole: Any = None
            if share.within == "report":
                whole = (
                    self._visible_total(result, rows, aggregate)
                    if top
                    else result.report_total(share.total)[0]
                )
            shares.append((share, aggregate, part_index, whole))
            columns.append(_share_column(share, aggregate, share.key in block.bars))
        deepest = levels[-1] if levels else {}

        def row_item(row: Sequence[Any], prefix: tuple[Any, ...] = ()) -> RowItem:
            cells = [make(row[index]) for index, make in makers]
            for share, _, part_index, whole in shares:
                part = row[part_index] if part_index is not None else None
                if share.within == "group":
                    whole = deepest.get(prefix, {}).get(share.total)
                cells.append(_cell(_percent(part, whole), "percent", "decimal"))
            tones = None
            if painted:
                tones = [_tone(row[index], rules, kind) for index, rules, kind in painters]
                tones += [None] * len(shares)
                if not any(tones):
                    tones = None
            return _fast(RowItem, type="row", cells=cells, tones=tones, total=False)

        def items(
            chunk: list[Sequence[Any]], level: int, prefix: tuple[Any, ...]
        ) -> list[TableItem]:
            if level == len(group_keys):
                return [row_item(row, prefix) for row in chunk]
            index, output = result.column(group_keys[level])
            grouped: list[TableItem] = []
            for value, members in itertools.groupby(chunk, key=lambda row: row[index]):
                key = (*prefix, value)
                fmt = output.format or default_format(output.kind)
                cell = _cell(value, fmt, output.kind)
                shown = cell.text or BLANK_GROUP
                totals = levels[level].get(key, {}) if level < len(levels) else {}
                grouped.append(
                    GroupItem(
                        level=level + 1,
                        label=output.label,
                        value=Cell(text=shown, value=cell.value),
                        format=fmt,
                        title=f"{output.label}: {shown}",
                        items=items(list(members), level + 1, key),
                        subtotals=[
                            _total(k, totals.get(k), agg)
                            for k in block.group_subtotals
                            for agg in result.compiled.group_aggregates
                            if agg.key == k
                        ],
                    )
                )
            return grouped

        totals = []
        for key in block.totals:
            value, aggregate = result.report_total(key)
            if top:
                value = self._visible_total(result, rows, aggregate)
            totals.append(_total(key, value, aggregate))
        return DataTableOut(
            dataset=block.dataset,
            style=TableStyleOut.model_validate(block.style.model_dump()),
            columns=columns,
            items=items(list(rows), 0, ()),
            totals=totals,
            empty_message=None if rows else (block.empty_message or EMPTY),
            shown=len(rows),
            total=result.rows.total_rows,
            truncated=False if top else result.rows.truncated,
            notice=None
            if top
            else _notice(result, grouped=bool(group_keys), with_totals=bool(block.totals)),
            page_per_group=block.page_per_group and bool(group_keys),
        )

    @staticmethod
    def _visible_total(
        result: DatasetResult, rows: Sequence[Sequence[Any]], aggregate: AggregateColumn
    ) -> Any:
        values: list[Any] = []
        if aggregate.of is not None:
            index, _ = result.column(aggregate.of)
            values = [row[index] for row in rows]
        return _aggregate(aggregate.fn, values, len(rows))

    def _visible_group_totals(
        self, result: DatasetResult, rows: Sequence[Sequence[Any]], group_keys: list[str]
    ) -> list[dict[tuple[Any, ...], dict[str, Any]]]:
        """Os subtotais de cada grupo contando só as linhas que aparecem (“só os N primeiros”)."""
        indexes = [result.column(key)[0] for key in group_keys]
        levels: list[dict[tuple[Any, ...], dict[str, Any]]] = []
        for size in range(1, len(group_keys) + 1):
            members: dict[tuple[Any, ...], list[Sequence[Any]]] = {}
            for row in rows:
                members.setdefault(tuple(row[i] for i in indexes[:size]), []).append(row)
            levels.append(
                {
                    key: {
                        aggregate.key: self._visible_total(result, chunk, aggregate)
                        for aggregate in result.compiled.group_aggregates
                    }
                    for key, chunk in members.items()
                }
            )
        return levels

    def _summary(self, block: DataTableBlock) -> DataTableOut:
        """Só os totais de cada grupo: uma linha por grupo do nível mais de dentro, com os campos
        do agrupamento e os subtotais (“Departamento | Quantidade”). Vem das consultas de totais
        (todos os grupos, mesmo com muitos registros); a tela, o PDF e o Excel desenham como uma
        tabela comum."""
        result = self.results[block.dataset]
        dataset = next(d for d in self.definition.data.datasets if d.key == block.dataset)
        titles = {column.key: column.title for column in block.columns if column.title}
        group_keys = list(result.compiled.group_keys)
        aggregates = {a.key: a for a in result.compiled.group_aggregates}
        order = [a.key for a in result.compiled.group_aggregates]
        shown = [key for key in block.group_subtotals if key in aggregates]

        columns: list[ColumnOut] = []
        groups: list[tuple[int, str, str | None]] = []
        for key in group_keys:
            index, output = result.column(key)
            fmt = output.format or default_format(output.kind)
            numeric = output.kind in _NUMERIC
            columns.append(
                ColumnOut(
                    key=key,
                    title=titles.get(key) or output.label,
                    align="right" if numeric else "left",
                    width_pct=None,
                    format=fmt,
                )
            )
            groups.append((index, fmt, output.kind))
        for key in shown:
            aggregate = aggregates[key]
            columns.append(
                ColumnOut(
                    key=key,
                    title=aggregate.label,
                    align="right",
                    width_pct=None,
                    format=_aggregate_format(aggregate),
                    data_bar=key in block.bars,
                )
            )

        levels = result.rows.group_totals
        deepest = levels[len(group_keys) - 1] if len(levels) >= len(group_keys) else []
        directions = {item.key: item.dir for item in dataset.sort}
        size = len(group_keys)
        descending = [directions.get(key) == "desc" for key in group_keys]

        def compare(a: Sequence[Any], b: Sequence[Any]) -> int:
            for position in range(size):
                x, y = a[position], b[position]
                if x == y:
                    continue
                if x is None or y is None:  # vazios sempre por último
                    return 1 if x is None else -1
                left, right = _group_order(x), _group_order(y)
                if left == right:
                    continue
                result = -1 if left < right else 1
                return -result if descending[position] else result
            return 0

        rows = sorted(deepest, key=functools.cmp_to_key(compare))
        values_of = [dict(zip(order, row[size:], strict=True)) for row in rows]
        picked = [
            (row, values)
            for row, values in zip(rows, values_of, strict=True)
            if all(_passes(values.get(c.key), c.operator, c.value) for c in block.group_filter)
        ]
        if block.group_order is not None:
            key, desc = block.group_order.key, block.group_order.dir == "desc"
            filled = [item for item in picked if item[1].get(key) is not None]
            empty = [item for item in picked if item[1].get(key) is None]
            filled.sort(key=lambda item: item[1][key], reverse=desc)  # estável: empate na ordem
            picked = filled + empty
        if block.top is not None:
            picked = picked[: block.top]
        narrowed = len(picked) != len(rows) or bool(block.group_filter)
        rows = [row for row, _ in picked]

        def report_value(key: str, aggregate: AggregateColumn) -> Any:
            """O total geral de `key` — com grupos filtrados ou cortados, só dos que aparecem."""
            if narrowed:
                if key not in order or aggregate.fn in {"avg", "count_distinct"}:
                    return None
                shown_values = [v[key] for _, v in picked if v.get(key) is not None]
                if aggregate.fn in {"count", "sum"}:
                    return sum(shown_values) if shown_values else 0
                pick = min if aggregate.fn == "min" else max
                return pick(shown_values) if shown_values else None
            return result.report_total(key)[0]

        wholes = {}
        for share in block.shares:
            aggregate = aggregates[share.total]
            wholes[share.key] = report_value(share.total, aggregate)
            columns.append(_share_column(share, aggregate, share.key in block.bars))
        items: list[TableItem] = []
        for row in rows:
            cells = []
            for (_, fmt, kind), value in zip(groups, row[:size], strict=True):
                cell = _cell(value, fmt, kind)
                cells.append(Cell(text=cell.text or BLANK_GROUP, value=cell.value))
            values = dict(zip(order, row[size:], strict=True))
            cells += [_aggregate_cell(values.get(key), aggregates[key]) for key in shown]
            cells += [
                _cell(_percent(values.get(share.total), wholes[share.key]), "percent", "decimal")
                for share in block.shares
            ]
            items.append(RowItem(cells=cells))

        totals = []
        for key in block.totals:
            _, aggregate = result.report_total(key)
            # Só alguns grupos: o total geral conta só eles — dá para somar contagens e somas e
            # pegar o maior e o menor; média e “distintos” não saem dos grupos (ficam fora).
            if narrowed and (key not in order or aggregate.fn in {"avg", "count_distinct"}):
                continue
            totals.append(_total(key, report_value(key, aggregate), aggregate))
        return DataTableOut(
            dataset=block.dataset,
            style=TableStyleOut.model_validate(block.style.model_dump()),
            columns=columns,
            items=items,
            totals=totals,
            empty_message=None if items else (block.empty_message or EMPTY),
            shown=len(items),
            total=result.rows.total_rows,
            truncated=False,
            notice=None,
            summary=True,
        )

    def _pivot(self, block: DataTableBlock) -> DataTableOut:
        """Matriz (tabela cruzada): os grupos de fora nas linhas, o último agrupamento nas
        colunas e o total `pivot_value` em cada cruzamento; a coluna “Total” de cada linha, a
        linha “Total” embaixo e, com `pivot_change`, a variação em % de uma coluna para a
        anterior (“este mês x mês passado”). Vem das mesmas consultas de totais por grupo."""
        result = self.results[block.dataset]
        dataset = next(d for d in self.definition.data.datasets if d.key == block.dataset)
        titles = {column.key: column.title for column in block.columns if column.title}
        group_keys = list(result.compiled.group_keys)
        size = len(group_keys) - 1  # os agrupamentos das linhas; o último vira as colunas
        aggregates = {a.key: a for a in result.compiled.group_aggregates}
        order = [a.key for a in result.compiled.group_aggregates]
        value_key = block.pivot_value or block.group_subtotals[0]
        aggregate = aggregates[value_key]
        value_format = _aggregate_format(aggregate)
        levels = result.rows.group_totals
        row_level = levels[size - 1] if len(levels) > size else []
        cell_level = levels[size] if len(levels) > size else []
        directions = {item.key: item.dir for item in dataset.sort}

        def compare(a: Sequence[Any], b: Sequence[Any]) -> int:
            for position in range(size):
                x, y = a[position], b[position]
                if x == y:
                    continue
                if x is None or y is None:
                    return 1 if x is None else -1
                left, right = _group_order(x), _group_order(y)
                if left == right:
                    continue
                result = -1 if left < right else 1
                return -result if directions.get(group_keys[position]) == "desc" else result
            return 0

        rows = sorted(row_level, key=functools.cmp_to_key(compare))
        picked: list[tuple[Sequence[Any], dict[str, Any]]] = []
        for row in rows:
            values = dict(zip(order, row[size:], strict=True))
            if all(_passes(values.get(c.key), c.operator, c.value) for c in block.group_filter):
                picked.append((row, values))
        if block.group_order is not None:
            key, desc = block.group_order.key, block.group_order.dir == "desc"
            filled = [item for item in picked if item[1].get(key) is not None]
            empty = [item for item in picked if item[1].get(key) is None]
            filled.sort(key=lambda item: item[1][key], reverse=desc)
            picked = filled + empty
        if block.top is not None:
            picked = picked[: block.top]
        narrowed = len(picked) != len(rows)

        # As colunas: os valores do último agrupamento, na ordem dele (vazio por último).
        crossing: dict[tuple[tuple[Any, ...], Any], Any] = {}
        found: list[Any] = []
        for row in cell_level:
            values = dict(zip(order, row[size + 1 :], strict=True))
            crossing[(tuple(row[:size]), row[size])] = values.get(value_key)
            if row[size] not in found:
                found.append(row[size])
        present = sorted((v for v in found if v is not None), key=_group_order)
        if directions.get(group_keys[-1]) == "desc":
            present.reverse()
        across = present + ([None] if None in found else [])
        notice = None
        if len(across) > MAX_PIVOT_COLUMNS:
            notice = (
                f"Mostrando as primeiras {MAX_PIVOT_COLUMNS} de {_count(len(across))} colunas da "
                "matriz."
            )
            across = across[:MAX_PIVOT_COLUMNS]

        columns: list[ColumnOut] = []
        groups: list[tuple[str | None, str | None]] = []
        for key in group_keys[:size]:
            _, output = result.column(key)
            fmt = output.format or default_format(output.kind)
            columns.append(
                ColumnOut(
                    key=key,
                    title=titles.get(key) or output.label,
                    align="right" if output.kind in _NUMERIC else "left",
                    width_pct=None,
                    format=fmt,
                )
            )
            groups.append((fmt, output.kind))
        _, across_output = result.column(group_keys[-1])
        across_format = across_output.format or default_format(across_output.kind)
        bar = value_key in block.bars
        for index, value in enumerate(across):
            title = _cell(value, across_format, across_output.kind).text or BLANK_GROUP
            columns.append(
                ColumnOut(
                    key=f"pivot_{index}",
                    title=title,
                    align="right",
                    width_pct=None,
                    format=value_format,
                    data_bar=bar,
                )
            )
            if block.pivot_change and index > 0:
                columns.append(
                    ColumnOut(
                        key=f"change_{index}",
                        title="Var. %",
                        align="right",
                        width_pct=None,
                        format="percent",
                    )
                )
        columns.append(
            ColumnOut(
                key="pivot_total", title="Total", align="right", width_pct=None, format=value_format
            )
        )

        def line(values: Sequence[Any], total: Any) -> list[Cell]:
            cells: list[Cell] = []
            for index, value in enumerate(values):
                cells.append(_aggregate_cell(value, aggregate))
                if block.pivot_change and index > 0:
                    cells.append(_cell(_change(values[index - 1], value), "percent", "decimal"))
            cells.append(_aggregate_cell(total, aggregate))
            return cells

        items: list[TableItem] = []
        by_column: list[list[Any]] = [[] for _ in across]
        row_totals: list[Any] = []
        for entry, values in picked:
            prefix = tuple(entry[:size])
            heads = []
            for (head_format, kind), value in zip(groups, prefix, strict=True):
                cell = _cell(value, head_format, kind)
                heads.append(Cell(text=cell.text or BLANK_GROUP, value=cell.value))
            crossed = [crossing.get((prefix, value)) for value in across]
            for index, value in enumerate(crossed):
                by_column[index].append(value)
            row_totals.append(values.get(value_key))
            items.append(RowItem(cells=heads + line(crossed, values.get(value_key))))

        if items:
            grand: Any = _combine(aggregate.fn, row_totals)
            if not narrowed:
                with contextlib.suppress(KeyError):  # o total sem escopo de relatório
                    grand = result.report_total(value_key)[0]
            label = [Cell(text="Total", value="Total")] + [
                Cell(text="", value=None) for _ in groups[1:]
            ]
            sums = [_combine(aggregate.fn, values) for values in by_column]
            items.append(RowItem(cells=label + line(sums, grand), total=True))
        return DataTableOut(
            dataset=block.dataset,
            style=TableStyleOut.model_validate(block.style.model_dump()),
            columns=columns,
            items=items,
            totals=[],
            empty_message=None if items else (block.empty_message or EMPTY),
            shown=len(picked),
            total=result.rows.total_rows,
            truncated=False,
            notice=notice,
            summary=True,
        )

    # --- Gráficos -----------------------------------------------------------------------------

    def _chart(self, block: ChartBlock) -> ChartOut:
        """Um ponto por grupo do primeiro nível, com o total `value` do grupo — das consultas de
        totais (todos os grupos, mesmo com muitos registros)."""
        result = self.results[block.dataset]
        dataset = next(d for d in self.definition.data.datasets if d.key == block.dataset)
        group_key = result.compiled.group_keys[0]
        _, output = result.column(group_key)
        fmt = output.format or default_format(output.kind)
        position = next(
            i for i, a in enumerate(result.compiled.group_aggregates) if a.key == block.value
        )
        aggregate = result.compiled.group_aggregates[position]
        rows = [(row[0], row[1 + position]) for row in (result.rows.group_totals or [[]])[0]]

        filled = [row for row in rows if row[0] is not None]
        blank = [row for row in rows if row[0] is None]
        desc = any(item.key == group_key and item.dir == "desc" for item in dataset.sort)
        filled.sort(key=lambda row: _group_order(row[0]), reverse=desc)
        rows = filled + blank  # vazios sempre por último
        if block.order != "group":
            valued = [row for row in rows if row[1] is not None]
            valued.sort(key=lambda row: row[1], reverse=block.order == "value_desc")
            rows = valued + [row for row in rows if row[1] is None]

        total = len(rows)
        notice = None
        if block.top is not None:
            rows = rows[: block.top]
        elif block.kind == "pie" and len(rows) > PIE_MAX:
            if aggregate.fn in {"count", "sum"}:
                biggest = sorted(rows, key=lambda row: row[1] or 0, reverse=True)
                kept = {id(row) for row in biggest[: PIE_MAX - 1]}
                rest = [row for row in rows if id(row) not in kept]
                others = sum(row[1] or 0 for row in rest)
                rows = [row for row in rows if id(row) in kept]
                rows.append((_OTHERS, others))
                notice = f"{_count(len(rest))} grupos menores aparecem juntos em “Outros”."
            else:
                rows = rows[:PIE_MAX]
        if len(rows) > MAX_CHART_ITEMS:
            rows = rows[:MAX_CHART_ITEMS]
        if notice is None and len(rows) < total and block.top is None:
            notice = f"Mostrando {_count(len(rows))} de {_count(total)} grupos."

        points = []
        for value, amount in rows:
            label = "Outros" if value is _OTHERS else format_value(value, fmt, output.kind)
            number = float(amount) if isinstance(amount, int | float | Decimal) else None
            points.append(
                ChartPointOut(
                    label=label or BLANK_GROUP,
                    value=number,
                    text=_aggregate_cell(amount, aggregate).text,
                )
            )
        chart = ChartOut(
            kind=block.kind,
            title=block.title,
            group_label=output.label,
            value_label=aggregate.label,
            format=_aggregate_format(aggregate),
            show_values=block.show_values,
            points=points,
            notice=notice,
        )
        chart.svg = chart_svg(chart)
        return chart

    @staticmethod
    def _group_totals(result: DatasetResult) -> list[dict[tuple[Any, ...], dict[str, Any]]]:
        """Por nível: valores do agrupamento → {chave do total: valor}."""
        keys = [aggregate.key for aggregate in result.compiled.group_aggregates]
        levels = []
        for level, rows in enumerate(result.rows.group_totals):
            size = level + 1
            levels.append(
                {tuple(row[:size]): dict(zip(keys, row[size:], strict=True)) for row in rows}
            )
        return levels

    # --- Fichas -------------------------------------------------------------------------------

    @staticmethod
    def _record_fields(block: RecordSectionBlock) -> list[FieldInline]:
        """Os campos que a ficha mostra, na ordem em que aparecem (sem repetir)."""
        found: dict[str, FieldInline] = {}
        for child in block.content:
            if isinstance(child, HeadingBlock | ParagraphBlock):
                for inline in child.content:
                    if isinstance(inline, FieldInline):
                        found.setdefault(inline.key, inline)
        return list(found.values())

    def _records(self, block: RecordSectionBlock) -> RecordSectionOut:
        result = self.results[block.dataset]
        rows = result.rows.rows
        # Para o Excel: os campos da ficha como colunas (a tela e o PDF usam só o conteúdo).
        columns: list[ColumnOut] = []
        cells: list[tuple[int, str, str | None]] = []
        if self.record_fields:
            for inline in self._record_fields(block):
                index, output = result.column(inline.key)
                fmt = inline.format or output.format or default_format(output.kind)
                columns.append(
                    ColumnOut(
                        key=inline.key, title=output.label, align="left", width_pct=None, format=fmt
                    )
                )
                cells.append((index, fmt, output.kind))
        return RecordSectionOut(
            dataset=block.dataset,
            page_break_between=block.page_break_between,
            columns=columns,
            records=[
                RecordOut(
                    content=[self._text_block(child, (result, row)) for child in block.content],
                    cells=[_cell(row[index], fmt, kind) for index, fmt, kind in cells],
                )
                for row in rows
            ],
            empty_message=None if rows else EMPTY,
            shown=len(rows),
            total=result.rows.total_rows,
            truncated=result.rows.truncated,
            notice=_notice(result, grouped=False, with_totals=False),
        )


def build_report(
    definition: ReportDefinition,
    results: Mapping[str, DatasetResult],
    values: Mapping[str, Any],
    now: datetime,
    *,
    record_fields: bool = False,
    with_values: bool = True,
) -> RenderedReport:
    """`record_fields`: também os campos de cada ficha como células (para o Excel);
    `with_values`: o valor original de cada célula da tabela (só o Excel precisa)."""
    return ReportBuilder(
        definition, results, values, now, record_fields=record_fields, with_values=with_values
    ).build()
