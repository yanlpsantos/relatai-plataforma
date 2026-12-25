"""Documento de relatório → consultas SQLAlchemy seguras, no dialeto de cada banco.

Regras (ver docs/DATABASE_CONNECTORS.md):

- Tabelas e colunas saem do catálogo, só as usadas; nomes citados pelo dialeto. Nada digitado vira
  identificador.
- Valores sempre como parâmetros (`bindparam`), nunca colados no SQL.
- Junções `LEFT OUTER` pelas ligações: registro sem o dado ligado continua aparecendo.
- Texto: "contém/começa/termina" ignoram maiúsculas; curingas do valor viram letras comuns.
- Ordenação: campos do agrupamento primeiro; vazios sempre por último; texto em ordem alfabética
  brasileira, seja qual for a regra do banco; chave da tabela principal como desempate (o mesmo
  relatório sai na mesma ordem em qualquer banco).
- Linhas: limite + 1 (para saber se cortou). Totais: consultas próprias, sem limite, então contam
  tudo mesmo quando as linhas são cortadas.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from functools import reduce
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Integer,
    MetaData,
    Numeric,
    Select,
    String,
    Table,
    Time,
    and_,
    bindparam,
    case,
    cast,
    distinct,
    extract,
    func,
    literal,
    literal_column,
    not_,
    null,
    or_,
    select,
    type_coerce,
)
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import FromClause
from sqlalchemy.types import NullType, TypeEngine

from app.query_engine import dialects
from app.query_engine.plan import DatasetPlan, PlanError, TablePlan
from app.reports.definition import (
    ROOT,
    Condition,
    Expr,
    FieldExpr,
    FieldRef,
    FilterGroup,
    FunctionExpr,
    ParamExpr,
    RelativeDate,
    ValueExpr,
    relative_date,
)

_DECIMAL = Numeric(38, 10)
# Comparações dentro do se(…) de um cálculo.
_COMPARE: dict[str, Any] = {
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
    "gt": lambda a, b: a > b,
    "lt": lambda a, b: a < b,
    "ge": lambda a, b: a >= b,
    "le": lambda a, b: a <= b,
}


def sql_type(kind: str) -> TypeEngine[Any]:
    types: dict[str, TypeEngine[Any]] = {
        "text": String(),
        "integer": Integer(),
        "decimal": Numeric(asdecimal=True),
        "date": Date(),
        "datetime": DateTime(),
        "time": Time(),
        "boolean": Boolean(create_constraint=False),
    }
    return types.get(kind, NullType())


def convert(kind: str, value: Any) -> Any:
    """Valor do documento (JSON) → valor Python do tipo do campo, para o driver."""
    if value is None:
        return None
    if kind == "date" and isinstance(value, str):
        return date.fromisoformat(value)
    if kind == "datetime" and isinstance(value, str):
        return datetime.fromisoformat(value)
    if kind == "time" and isinstance(value, str):
        return time.fromisoformat(value)
    if kind == "decimal" and not isinstance(value, Decimal):
        return Decimal(str(value))
    return value


class MissingParameterError(Exception):
    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


@dataclass(frozen=True)
class OutputColumn:
    key: str
    label: str
    kind: str | None
    format: str | None


@dataclass(frozen=True)
class AggregateColumn:
    key: str
    label: str
    fn: str
    kind: str | None
    format: str | None
    of: str | None = None  # o campo totalizado (para recontar só o que aparece)


@dataclass(frozen=True)
class CompiledDataset:
    key: str
    detail: Select[Any]  # colunas c0, c1… na ordem de `columns`
    columns: tuple[OutputColumn, ...]
    limit: int
    group_keys: tuple[str, ...]
    # Totais por grupo, um por nível de agrupamento (o nível i agrupa pelos i+1 primeiros
    # campos): colunas g0…gi (valores do agrupamento) e depois a0… (totais).
    group_totals: tuple[Select[Any], ...]
    group_aggregates: tuple[AggregateColumn, ...]
    # Total geral: uma linha com `n` (quantidade de registros, sempre) e depois a0…
    report_totals: Select[Any]
    report_aggregates: tuple[AggregateColumn, ...]


class DatasetCompiler:
    """Compila um conjunto de dados.

    `values` são os valores dos parâmetros, já convertidos. `None` = modo "mostrar SQL": cada
    parâmetro vira um marcador com o nome dele (`p_<chave>`), sem valor.
    """

    def __init__(
        self,
        plan: DatasetPlan,
        dialect: str,
        values: Mapping[str, Any] | None,
        max_rows: int | None = None,
    ) -> None:
        # Hoje em Brasília: as datas relativas dos filtros (“hoje − 90 dias”).
        self.today = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        self.plan = plan
        self.max_rows = max_rows
        self.dataset = plan.dataset
        self.dialect = dialect
        self.values = values
        self.aliases: dict[str, FromClause] = {}
        self.kinds: dict[str, str | None] = {}  # chave de saída → tipo lógico
        self.expressions: dict[str, ColumnElement[Any]] = {}

    # --- Tabelas e junções --------------------------------------------------------------------

    def _needed_columns(self) -> dict[str, set[str]]:
        needed: dict[str, set[str]] = {ROOT: set(self.plan.root.primary_key)}

        def add(ref: FieldRef) -> None:
            needed.setdefault(ref.table, set()).add(ref.column)

        for item in self.dataset.fields:
            add(item.ref)

        def walk_expr(expr: Expr) -> None:
            if isinstance(expr, FieldExpr):
                add(expr.field)
            elif isinstance(expr, FunctionExpr):
                for arg in expr.args:
                    walk_expr(arg)

        for calculated in self.dataset.calculated:
            walk_expr(calculated.expr)

        def walk_filter(group: FilterGroup) -> None:
            for item in group.items:
                if isinstance(item, FilterGroup):
                    walk_filter(item)
                elif item.field is not None:
                    add(item.field)

        if self.dataset.filter is not None:
            walk_filter(self.dataset.filter)
        for join in self.plan.joins:
            needed.setdefault(join.source, set()).update(a for a, _ in join.pairs)
            needed.setdefault(join.key, set()).update(b for _, b in join.pairs)
        return needed

    def _from(self) -> FromClause:
        needed = self._needed_columns()
        # Uma `Table` por tabela física (com as colunas de todos os apelidos dela) e um apelido
        # por uso: dá para ter colaborador e gestor, ambos de `employees`.
        physical: dict[tuple[str, str], tuple[TablePlan, set[str]]] = {}
        for alias, columns in needed.items():
            table = self.plan.table(alias)
            entry = physical.setdefault((table.schema, table.name), (table, set()))
            entry[1].update(columns)
        metadata = MetaData()
        tables = {
            key: Table(
                table.name,
                metadata,
                *(Column(name, sql_type(table.columns[name])) for name in sorted(columns)),
                schema=table.schema,
            )
            for key, (table, columns) in physical.items()
        }
        order = [ROOT, *(join.key for join in self.plan.joins)]
        for index, alias in enumerate(order):
            table = self.plan.table(alias)
            self.aliases[alias] = tables[(table.schema, table.name)].alias(f"t{index}")

        clause: FromClause = self.aliases[ROOT]
        for join in self.plan.joins:
            source, target = self.aliases[join.source], self.aliases[join.key]
            condition = and_(*(source.c[a] == target.c[b] for a, b in join.pairs))
            clause = clause.outerjoin(target, condition)
        return clause

    def _field(self, ref: FieldRef) -> ColumnElement[Any]:
        try:
            return self.aliases[ref.table].c[ref.column]
        except KeyError as exc:
            raise PlanError(f"campo desconhecido: {ref.table}.{ref.column}") from exc

    # --- Parâmetros ---------------------------------------------------------------------------

    def _param(self, key: str, kind: str, *, expanding: bool = False) -> ColumnElement[Any] | None:
        """Marcador do parâmetro; None quando é opcional e não foi informado."""
        parameter = self.plan.parameters.get(key)
        if parameter is None:
            raise PlanError(f"parâmetro desconhecido: {key}")
        name = f"p_{key}"
        if self.values is None:
            return bindparam(name, None, type_=sql_type(kind))  # sem valor: só o marcador
        value = self.values.get(key)
        if value is None or value == []:
            if parameter.required:
                raise MissingParameterError(key)
            return None
        if expanding:
            values = [convert(kind, item) for item in value]
            return bindparam(name, values, type_=sql_type(kind), expanding=True)
        return bindparam(name, convert(kind, value), type_=sql_type(kind))

    # --- Cálculos -----------------------------------------------------------------------------

    def _expr(self, expr: Expr) -> tuple[ColumnElement[Any], str | None]:
        if isinstance(expr, FieldExpr):
            kind = self.plan.column_type(expr.field.table, expr.field.column)
            return self._field(expr.field), kind
        if isinstance(expr, ValueExpr):
            value = expr.value
            if isinstance(value, bool):
                return literal(value, Boolean()), "boolean"
            if isinstance(value, int):
                return literal(value, Integer()), "integer"
            if isinstance(value, float):
                return literal(Decimal(str(value)), _DECIMAL), "decimal"
            try:
                return literal(date.fromisoformat(value), Date()), "date"
            except ValueError:
                return literal(value, String()), "text"
        if isinstance(expr, ParamExpr):
            parameter = self.plan.parameters[expr.param]
            marker = self._param(expr.param, parameter.type)
            return (marker if marker is not None else null()), parameter.type
        return self._function(expr)

    def _function(self, expr: FunctionExpr) -> tuple[ColumnElement[Any], str | None]:
        args = [self._expr(arg) for arg in expr.args]
        values = [value for value, _ in args]
        kinds = [kind for _, kind in args]
        fn, d = expr.fn, self.dialect
        if fn in {"add", "subtract", "multiply"}:
            a, b = values
            result = {"add": a + b, "subtract": a - b, "multiply": a * b}[fn]
            kind = "integer" if kinds == ["integer", "integer"] else "decimal"
            return result, kind
        if fn == "divide":
            a, b = values
            # Divisão por zero dá vazio; o CAST evita a divisão inteira (7 / 2 = 3).
            zero = literal_column("0", Integer)
            return cast(a, _DECIMAL) / func.nullif(b, zero), "decimal"
        if fn == "round":
            digits = expr.args[1]
            assert isinstance(digits, ValueExpr) and isinstance(digits.value, int)  # noqa: S101
            places = literal_column(str(int(digits.value)), Integer)  # 0 a 6, conferido antes
            return func.round(cast(values[0], _DECIMAL), places, type_=_DECIMAL), "decimal"
        if fn == "coalesce":
            return func.coalesce(*values, type_=sql_type(kinds[0] or "")), kinds[0]
        if fn == "concat":
            texts = [
                dialects.number_text(value) if kind == "integer" else value
                for value, kind in zip(values, kinds, strict=True)
            ]
            parts = [func.coalesce(value, literal(""), type_=String()) for value in texts]
            return reduce(lambda a, b: a + b, parts), "text"
        if fn in {"upper", "lower"}:
            return getattr(func, fn)(values[0], type_=String()), "text"
        if fn == "trim":
            return dialects.trim(d, values[0]), "text"
        if fn == "today":
            return dialects.today(d), "date"
        if fn in {"year", "month", "day"}:
            return cast(extract(fn, values[0]), Integer), "integer"
        if fn == "add_years":
            return dialects.add_years(d, values[0], values[1]), "date"
        if fn == "add_months":
            return dialects.add_months(d, values[0], values[1]), "date"
        if fn == "next_anniversary":
            return dialects.next_anniversary(d, values[0]), "date"
        if fn == "interval_text":
            return dialects.interval_text(d, values[0], values[1]), "text"
        if fn == "add_days":
            return dialects.add_days(d, values[0], values[1]), "date"
        if fn == "weekday_name":
            return dialects.weekday_name(d, values[0]), "text"
        if fn == "month_name":
            return dialects.month_name(d, values[0]), "text"
        if fn == "format_date":
            pattern = expr.args[1]
            assert isinstance(pattern, ValueExpr) and isinstance(pattern.value, str)  # noqa: S101
            return dialects.format_date(d, values[0], pattern.value), "text"
        if fn == "first_word":
            return dialects.first_word(d, values[0]), "text"
        if fn == "last_word":
            return dialects.last_word(d, values[0]), "text"
        if fn == "text_before":
            return dialects.text_before(d, values[0], values[1]), "text"
        if fn == "text_after":
            return dialects.text_after(d, values[0], values[1]), "text"
        if fn == "remove_accents":
            return dialects.remove_accents(d, values[0]), "text"
        if fn == "replace":
            return dialects.replace(d, values[0], values[1], values[2]), "text"
        if fn in _COMPARE:
            a, b = values
            return _COMPARE[fn](a, b), "boolean"
        if fn == "and":
            return and_(*values), "boolean"
        if fn == "or":
            return or_(*values), "boolean"
        if fn == "not":
            return not_(values[0]), "boolean"
        if fn == "is_empty":
            return dialects.is_empty(d, values[0], kinds[0]), "boolean"
        if fn == "if":
            condition, yes, no = values
            result_kind = "decimal" if {kinds[1], kinds[2]} == {"integer", "decimal"} else kinds[1]
            # Sem CAST no SQL (no SQL Server, CAST AS VARCHAR corta em 30 letras): o tipo vale só
            # para ler o resultado.
            chosen = case((condition, yes), else_=no)
            return type_coerce(chosen, sql_type(result_kind or "")), result_kind
        if fn == "abs":
            return func.abs(values[0], type_=sql_type(kinds[0] or "decimal")), kinds[0]
        if fn == "left":
            return dialects.left(d, values[0], values[1]), "text"
        if fn == "right":
            return dialects.right(d, values[0], values[1]), "text"
        if fn == "length":
            return dialects.length(d, values[0]), "integer"
        if fn == "days_between":
            return dialects.days_between(d, values[0], values[1]), "integer"
        if fn == "months_between":
            return dialects.months_between(values[0], values[1]), "integer"
        if fn == "years_between":
            return dialects.years_between(values[0], values[1]), "integer"
        raise PlanError(f"função desconhecida: {fn}")

    # --- Filtros ------------------------------------------------------------------------------

    def _filter(self, group: FilterGroup) -> ColumnElement[bool] | None:
        parts = [
            self._filter(item) if isinstance(item, FilterGroup) else self._condition(item)
            for item in group.items
        ]
        present = [part for part in parts if part is not None]
        if not present:
            return None  # só havia condições com parâmetros opcionais em branco
        return and_(*present) if group.op == "and" else or_(*present)

    def _values(self, condition: Condition, kind: str) -> list[ColumnElement[Any] | None] | None:
        """Marcadores dos valores da condição; None = condição ignorada (parâmetro em branco)."""
        typ = sql_type(kind)
        if condition.param is None:
            raw = condition.value
            items = raw if isinstance(raw, list) else [raw]
            return [bindparam(None, self._fixed(kind, item), type_=typ) for item in items]
        keys = condition.param if isinstance(condition.param, list) else [condition.param]
        markers = [
            self._param(key, kind, expanding=condition.operator == "in_list") for key in keys
        ]
        if condition.operator == "between":
            return markers if any(marker is not None for marker in markers) else None
        return None if markers[0] is None else markers

    def _fixed(self, kind: str, item: Any) -> Any:
        """O valor do filtro para o banco; data relativa calculada para hoje (Brasília) — no dia
        em que o relatório roda, também nos agendamentos."""
        if isinstance(item, RelativeDate):
            day = relative_date(item.relative, self.today, item.days)
            return datetime.combine(day, time(0, 0)) if kind == "datetime" else day
        return convert(kind, item)

    def _condition(self, condition: Condition) -> ColumnElement[bool] | None:
        if condition.field is not None:
            kind = self.plan.column_type(condition.field.table, condition.field.column)
            column = self._field(condition.field)
        else:
            # Filtro num cálculo (ex.: dias até o aniversário): a mesma conta da coluna.
            key = condition.calc or ""
            kind, column = self.kinds[key] or "text", self.expressions[key]
        op = condition.operator
        text = kind == "text"

        if op in {"is_empty", "is_not_empty"}:
            blank = text and not dialects.empty_string_is_null(self.dialect)
            if op == "is_empty":
                return or_(column.is_(None), column == "") if blank else column.is_(None)
            return and_(column.is_not(None), column != "") if blank else column.is_not(None)

        if op in {"contains", "starts_with", "ends_with"}:
            param = condition.param
            if isinstance(param, str) and self._param(param, kind) is None:
                return None  # parâmetro opcional em branco
            return self._like(condition, column)

        markers = self._values(condition, kind)
        if markers is None:
            return None
        if op == "in_list":
            if condition.param is not None:
                marker = markers[0]
                if self.values is None or marker is None:  # mostrar SQL: um marcador
                    return column.in_([marker])
                return column.in_(marker)
            return column.in_(markers)
        if op == "between":
            start, end = markers
            if start is not None and end is not None:
                return column.between(start, end)
            # Só um dos lados informado ("a partir de" ou "até").
            return column >= start if start is not None else column <= end
        value = markers[0]
        comparisons = {
            "equals": lambda: column == value,
            # "é diferente de" também traz os vazios (quem não tem valor é diferente de X).
            "not_equals": lambda: or_(column != value, column.is_(None)),
            "greater_than": lambda: column > value,
            "less_than": lambda: column < value,
            "greater_or_equal": lambda: column >= value,
            "less_or_equal": lambda: column <= value,
        }
        return comparisons[op]()

    def _like(self, condition: Condition, column: ColumnElement[Any]) -> ColumnElement[bool]:
        op = condition.operator
        prefix = op in {"contains", "ends_with"}
        suffix = op in {"contains", "starts_with"}
        if condition.param is not None and self.values is None:
            pattern: ColumnElement[Any] = bindparam(f"p_{condition.param}", None, type_=String())
        else:
            if isinstance(condition.param, str):
                raw = self.values.get(condition.param, "") if self.values else ""
            else:
                raw = condition.value
            text = dialects.like_pattern(
                self.dialect, str(raw).lower(), prefix=prefix, suffix=suffix
            )
            pattern = bindparam(None, text, type_=String())
        # Ignora maiúsculas: os dois lados em minúsculas (acentos dependem do banco).
        return func.lower(column).like(pattern, escape=dialects.LIKE_ESCAPE)

    # --- Ordem, totais e montagem -------------------------------------------------------------

    def _sort(self, key: str, descending: bool) -> list[ColumnElement[Any]]:
        """Vazios por último; texto em ordem alfabética brasileira (ver `dialects`)."""
        expr = self.expressions[key]
        flag = case(
            (expr.is_(None), literal_column("1", Integer)), else_=literal_column("0", Integer)
        )
        keys = dialects.alphabetical(self.dialect, expr) if self.kinds[key] == "text" else [expr]
        return [flag.asc(), *(k.desc() if descending else k.asc() for k in keys)]

    def _ordering(self) -> list[ColumnElement[Any]]:
        directions = {item.key: item.dir == "desc" for item in self.dataset.sort}
        keys = [*self.dataset.group_by]
        keys += [item.key for item in self.dataset.sort if item.key not in keys]
        ordering: list[ColumnElement[Any]] = []
        for key in keys:
            ordering += self._sort(key, directions.get(key, False))
        root = self.aliases[ROOT]
        ordering += [root.c[name].asc() for name in self.plan.root.primary_key]
        return ordering

    def _aggregate(self, fn: str, operand: ColumnElement[Any] | None) -> ColumnElement[Any]:
        if fn == "count":
            return func.count() if operand is None else func.count(operand)
        if operand is None:
            raise PlanError(f"total sem campo: {fn}")
        if fn == "count_distinct":
            return func.count(distinct(operand))
        if fn == "avg":
            # Média de inteiros não pode truncar; 6 casas: cada banco devolve uma quantidade de
            # casas diferente (o PostgreSQL, 16; o SQL Server corta em 10).
            average = func.avg(cast(operand, _DECIMAL))
            return cast(func.round(average, literal_column("6", Integer)), _DECIMAL)
        result: ColumnElement[Any] = getattr(func, fn)(operand)
        return result

    def compile(self) -> CompiledDataset:
        clause = self._from()
        dataset = self.dataset
        columns: list[OutputColumn] = []
        for item in dataset.fields:
            field_kind = self.plan.column_type(item.ref.table, item.ref.column)
            self.expressions[item.key] = self._field(item.ref)
            self.kinds[item.key] = field_kind
            label = item.label or self.plan.table(item.ref.table).labels[item.ref.column]
            columns.append(OutputColumn(item.key, label, field_kind, item.format))
        for calculated in dataset.calculated:
            expr, kind = self._expr(calculated.expr)
            self.expressions[calculated.key] = expr
            self.kinds[calculated.key] = kind
            columns.append(
                OutputColumn(
                    calculated.key, calculated.label or calculated.key, kind, calculated.format
                )
            )
        where = self._filter(dataset.filter) if dataset.filter is not None else None

        selected = [self.expressions[column.key].label(f"c{i}") for i, column in enumerate(columns)]
        if not selected:  # nenhum campo (ex.: só totais por um cálculo): uma coluna qualquer
            selected = [literal_column("1", Integer).label("c")]
        detail = select(*selected).select_from(clause)
        if where is not None:
            detail = detail.where(where)
        limit = min(dataset.limit, self.max_rows) if self.max_rows else dataset.limit
        detail = detail.order_by(*self._ordering()).limit(limit + 1)

        group_aggs = [a for a in dataset.aggregates if a.scope in {"group", "both"}]
        report_aggs = [a for a in dataset.aggregates if a.scope in {"report", "both"}]
        group_totals = (
            tuple(
                self._totals(clause, where, group_aggs, levels=level + 1)
                for level in range(len(dataset.group_by))
            )
            if group_aggs
            else ()
        )
        return CompiledDataset(
            key=dataset.key,
            detail=detail,
            columns=tuple(columns),
            limit=limit,
            group_keys=tuple(dataset.group_by),
            group_totals=group_totals,
            group_aggregates=tuple(self._aggregate_column(a) for a in group_aggs)
            if group_totals
            else (),
            report_totals=self._totals(clause, where, report_aggs, levels=0),
            report_aggregates=tuple(self._aggregate_column(a) for a in report_aggs),
        )

    def _aggregate_column(self, aggregate: Any) -> AggregateColumn:
        of_kind = self.kinds.get(aggregate.of) if aggregate.of else None
        kind = {
            "count": "integer",
            "count_distinct": "integer",
            "avg": "decimal",
        }.get(aggregate.fn, of_kind)
        default = {
            "count": "Quantidade",
            "count_distinct": "Quantidade (sem repetir)",
            "sum": "Soma",
            "avg": "Média",
            "min": "Menor",
            "max": "Maior",
        }[aggregate.fn]
        return AggregateColumn(
            aggregate.key,
            aggregate.label or default,
            aggregate.fn,
            kind,
            aggregate.format,
            aggregate.of,
        )

    def _totals(
        self,
        clause: FromClause,
        where: ColumnElement[bool] | None,
        aggregates: list[Any],
        *,
        levels: int,
    ) -> Select[Any]:
        """Totais agrupados pelos `levels` primeiros campos do agrupamento (0 = total geral).

        O total geral sempre traz `n`, a quantidade de registros (para “mostrando N de M”).
        """
        # Subconsulta com as expressões já calculadas: o agrupamento usa as colunas dela, o que
        # evita diferenças entre bancos ao agrupar por cálculos.
        group_by = self.dataset.group_by[:levels]
        inner_columns = [self.expressions[key].label(f"g{i}") for i, key in enumerate(group_by)]
        operands = sorted({a.of for a in aggregates if a.of})
        inner_columns += [self.expressions[key].label(f"v{i}") for i, key in enumerate(operands)]
        if not inner_columns:
            inner_columns = [literal_column("1", Integer).label("v")]
        inner = select(*inner_columns).select_from(clause)
        if where is not None:
            inner = inner.where(where)
        rows = inner.subquery("d")

        group_columns = [rows.c[f"g{i}"] for i in range(len(group_by))]
        outer_columns: list[ColumnElement[Any]] = [
            column.label(f"g{i}") for i, column in enumerate(group_columns)
        ]
        if not levels:
            outer_columns.append(func.count().label("n"))
        for i, aggregate in enumerate(aggregates):
            operand = rows.c[f"v{operands.index(aggregate.of)}"] if aggregate.of else None
            outer_columns.append(self._aggregate(aggregate.fn, operand).label(f"a{i}"))
        query = select(*outer_columns).select_from(rows)
        if group_columns:
            query = query.group_by(*group_columns)
        return query


def compile_dataset(
    plan: DatasetPlan,
    dialect: str,
    values: Mapping[str, Any] | None,
    *,
    max_rows: int | None = None,
) -> CompiledDataset:
    """`max_rows` reduz o limite do relatório (ex.: pré-visualização); nunca aumenta."""
    return DatasetCompiler(plan, dialect, values, max_rows).compile()
