"""Conferência de um `ReportDefinition` contra o catálogo, com mensagens para leigos.

Duas etapas:

1. **Estrutura** (Pydantic): tipos, listas fechadas, tamanhos. Erros traduzidos para português.
2. **Catálogo**: tabelas, campos e ligações existem, estão em uso ("usar nos relatórios") e não
   sumiram do banco; operadores e totais combinam com o tipo de cada campo; valores são válidos;
   parâmetros, junções e conjuntos usados estão declarados.

Cada problema vem com o caminho no documento (`data.datasets[0].filter.items[1]`) para o editor
e o Copilot apontarem o lugar exato. Nada aqui consulta o banco do cliente.
"""

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import CatalogColumn, CatalogRelationship, CatalogTable
from app.catalog.naming import shown_name
from app.datasources.models import DataSource
from app.images.models import OrganizationImage
from app.reports.definition import (
    CONDITION_FUNCTIONS,
    DATE_PATTERNS,
    MAX_EXPRESSION_DEPTH,
    MAX_FILTER_CONDITIONS,
    MAX_FILTER_DEPTH,
    MAX_LIST_VALUES,
    ROOT,
    Aggregate,
    AggregateInline,
    ChartBlock,
    Condition,
    CurrentDateInline,
    Dataset,
    DataTableBlock,
    Expr,
    FieldExpr,
    FieldInline,
    FieldRef,
    FilterGroup,
    FunctionExpr,
    HeadingBlock,
    Highlight,
    ImageBlock,
    ParagraphBlock,
    Parameter,
    ParameterInline,
    ParamExpr,
    RecordSectionBlock,
    RelativeDate,
    ReportDefinition,
    ShareColumn,
    TableRef,
    ValueExpr,
)

TYPE_LABELS = {
    "text": "texto",
    "integer": "número inteiro",
    "decimal": "número decimal",
    "date": "data",
    "datetime": "data e hora",
    "time": "hora",
    "boolean": "sim/não",
    "binary": "arquivo",
    "other": "outro tipo",
}
OPERATOR_LABELS = {
    "equals": "é igual a",
    "not_equals": "é diferente de",
    "greater_than": "maior que",
    "less_than": "menor que",
    "greater_or_equal": "maior ou igual a",
    "less_or_equal": "menor ou igual a",
    "contains": "contém",
    "starts_with": "começa com",
    "ends_with": "termina com",
    "is_empty": "está vazio",
    "is_not_empty": "não está vazio",
    "between": "entre",
    "in_list": "está na lista",
}
_EMPTY = {"is_empty", "is_not_empty"}
_ORDER = {"equals", "not_equals", "greater_than", "less_than", "greater_or_equal", "less_or_equal"}
OPERATORS_BY_TYPE: dict[str, set[str]] = {
    "text": {"equals", "not_equals", "contains", "starts_with", "ends_with", "in_list"} | _EMPTY,
    "integer": _ORDER | {"between", "in_list"} | _EMPTY,
    "decimal": _ORDER | {"between", "in_list"} | _EMPTY,
    "date": _ORDER | {"between"} | _EMPTY,
    "datetime": _ORDER | {"between"} | _EMPTY,
    "time": _ORDER | {"between"} | _EMPTY,
    "boolean": {"equals"} | _EMPTY,
    "other": set(_EMPTY),
}
_NUMBERS = {"integer", "decimal"}
_DATES = {"date", "datetime"}
FORMATS_BY_TYPE: dict[str, set[str]] = {
    "text": {"text", "cpf", "cnpj"},
    "integer": {"text", "integer", "decimal", "currency_brl", "percent", "cpf", "cnpj"},
    "decimal": {"text", "integer", "decimal", "currency_brl", "percent"},
    "date": {"text", "date"},
    "datetime": {"text", "date", "datetime", "time"},
    "time": {"text", "time"},
    "boolean": {"text", "yes_no"},
    "other": {"text"},
}
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class Issue:
    path: str
    message: str


def _compatible(expected: str, actual: str) -> bool:
    """Tipos que podem ser comparados: iguais, dois números ou data com data e hora."""
    return (
        expected == actual
        or (expected in _NUMBERS and actual in _NUMBERS)
        or (expected in _DATES and actual in _DATES)
    )


def _value_problem(kind: str, value: Any) -> str | None:
    """Por que `value` não serve para um campo do tipo `kind` (None se serve)."""
    if kind == "text":
        if not isinstance(value, str):
            return "precisa ser um texto"
        return "pode ter no máximo 1000 caracteres" if len(value) > 1000 else None
    if kind == "integer":
        return (
            None
            if isinstance(value, int) and not isinstance(value, bool)
            else "precisa ser um número inteiro"
        )
    if kind == "decimal":
        return (
            None
            if isinstance(value, int | float) and not isinstance(value, bool)
            else "precisa ser um número"
        )
    if kind == "boolean":
        return None if isinstance(value, bool) else "precisa ser verdadeiro ou falso"
    parsers = {
        "date": (date.fromisoformat, "uma data válida (AAAA-MM-DD)"),
        "datetime": (datetime.fromisoformat, "uma data e hora válida (AAAA-MM-DD HH:MM)"),
        "time": (time.fromisoformat, "uma hora válida (HH:MM)"),
    }
    if kind in parsers:
        parse, expected = parsers[kind]
        try:
            if isinstance(value, str):
                parse(value)
                return None
        except ValueError:
            pass
        return f"precisa ser {expected}"
    return "não pode ser comparado"


# --- Etapa 1: estrutura --------------------------------------------------------------------------

_UNION_TAGS = {
    "condition",
    "group",
    "fn",
    "field",
    "value",
    "param",
    "text",
    "aggregate",
    "parameter",
    "current_date",
    "heading",
    "paragraph",
    "data_table",
    "record_section",
    "page_break",
    "page_number",
}


def _path(loc: Sequence[int | str]) -> str:
    parts: list[str] = []
    previous: int | str | None = None
    for item in loc:
        # O Pydantic põe a etiqueta do tipo (ex.: "heading") no caminho de uniões; não é campo.
        if (
            isinstance(item, str)
            and item in _UNION_TAGS
            and (isinstance(previous, int) or previous in {"expr", "filter"})
        ):
            previous = item
            continue
        if isinstance(item, int):
            parts.append(f"[{item}]")
        else:
            parts.append(f".{'schema' if item == 'schema_' else item}" if parts else item)
        previous = item
    return "".join(parts) or "(documento)"


def _structure_message(error: Any) -> str:
    kind = error["type"]
    ctx = error.get("ctx") or {}
    messages = {
        "missing": "Campo obrigatório.",
        "extra_forbidden": "Campo não reconhecido.",
        "string_type": "Precisa ser um texto.",
        "string_too_short": "Não pode ficar vazio.",
        "int_type": "Precisa ser um número inteiro.",
        "int_parsing": "Precisa ser um número inteiro.",
        "int_from_float": "Precisa ser um número inteiro.",
        "float_type": "Precisa ser um número.",
        "float_parsing": "Precisa ser um número.",
        "bool_type": "Precisa ser verdadeiro ou falso.",
        "bool_parsing": "Precisa ser verdadeiro ou falso.",
        "uuid_type": "Identificador inválido.",
        "uuid_parsing": "Identificador inválido.",
        "model_type": "Formato inválido: era esperado um objeto.",
        "model_attributes_type": "Formato inválido: era esperado um objeto.",
        "dict_type": "Formato inválido: era esperado um objeto.",
        "list_type": "Formato inválido: era esperada uma lista.",
        "tuple_type": "Formato inválido: era esperada uma lista.",
        "string_pattern_mismatch": (
            "Use só letras minúsculas sem acento, números e “_”, começando por letra "
            "(até 40 caracteres)."
        ),
        "union_tag_not_found": "Informe o tipo deste item.",
    }
    if kind in messages:
        return messages[kind]
    if kind == "string_too_long":
        return f"Pode ter no máximo {ctx.get('max_length')} caracteres."
    if kind == "too_short":
        if tuple(error.get("loc", ()))[-1:] == ("fields",):
            return "O relatório precisa de pelo menos um campo (ex.: o nome) na tabela."
        return f"Precisa de pelo menos {ctx.get('min_length')} item(ns)."
    if kind == "too_long":
        return f"Pode ter no máximo {ctx.get('max_length')} itens."
    if kind == "greater_than_equal":
        return f"Precisa ser no mínimo {ctx.get('ge')}."
    if kind == "less_than_equal":
        return f"Precisa ser no máximo {ctx.get('le')}."
    if kind == "literal_error":
        return f"Valor não permitido. Use um destes: {ctx.get('expected')}."
    if kind == "union_tag_invalid":
        return f"Tipo desconhecido: {ctx.get('tag')}. Use um destes: {ctx.get('expected_tags')}."
    if kind == "value_error":
        return str(error["msg"]).removeprefix("Value error, ")
    return "Valor inválido."


def parse_definition(payload: Any) -> tuple[ReportDefinition | None, list[Issue]]:
    try:
        return ReportDefinition.model_validate(payload), []
    except ValidationError as exc:
        issues = [Issue(_path(error["loc"]), _structure_message(error)) for error in exc.errors()]
        # Mesmo lugar, mensagens repetidas (uniões testam várias opções): mostra uma vez.
        return None, list(dict.fromkeys(issues))[:50]


# --- Etapa 2: catálogo ---------------------------------------------------------------------------


@dataclass
class _Output:
    """Campo, cálculo ou total de um conjunto: o que pode ser mostrado, ordenado, somado."""

    kind: str | None  # tipo lógico; None quando não deu para saber (erro já apontado)
    aggregate_scope: str | None = None


@dataclass
class _DatasetScope:
    dataset: Dataset
    path: str
    ok: bool = True  # fonte e tabela principal encontradas
    tables: dict[str, CatalogTable] = field(default_factory=dict)  # root/junção → tabela
    outputs: dict[str, _Output] = field(default_factory=dict)
    used_joins: set[str] = field(default_factory=set)


class DefinitionChecker:
    def __init__(self, session: AsyncSession, organization_id: uuid.UUID) -> None:
        self.session = session
        self.organization_id = organization_id
        self.errors: list[Issue] = []
        self.warnings: list[Issue] = []
        self.parameters: dict[str, Parameter] = {}
        self.used_parameters: set[str] = set()
        self.scopes: dict[str, _DatasetScope] = {}
        self._columns: dict[uuid.UUID, dict[str, CatalogColumn]] = {}
        self.images: list[tuple[str, uuid.UUID]] = []

    def error(self, path: str, message: str) -> None:
        self.errors.append(Issue(path, message))

    def warn(self, path: str, message: str) -> None:
        self.warnings.append(Issue(path, message))

    async def check(self, definition: ReportDefinition) -> None:
        self._check_parameters(definition.data.parameters)
        for index, dataset in enumerate(definition.data.datasets):
            path = f"data.datasets[{index}]"
            if dataset.key in self.scopes:
                self.error(f"{path}.key", f"Já existe outro conjunto de dados “{dataset.key}”.")
                continue
            scope = _DatasetScope(dataset, path)
            self.scopes[dataset.key] = scope
            await self._check_dataset(scope)
        self._check_layout(definition)
        await self._check_images()

        used_datasets = datasets_in_layout(definition)
        for key, scope in self.scopes.items():
            if key not in used_datasets:
                self.warn(scope.path, f"O conjunto de dados “{key}” não aparece no layout.")
        for index, parameter in enumerate(definition.data.parameters):
            if parameter.key not in self.used_parameters:
                self.warn(
                    f"data.parameters[{index}]",
                    f"O parâmetro “{parameter.label}” não é usado em nenhum lugar.",
                )

    # --- Parâmetros ---------------------------------------------------------------------------

    def _check_parameters(self, parameters: list[Parameter]) -> None:
        for index, parameter in enumerate(parameters):
            path = f"data.parameters[{index}]"
            if parameter.key in self.parameters:
                self.error(f"{path}.key", f"Já existe outro parâmetro “{parameter.key}”.")
                continue
            self.parameters[parameter.key] = parameter
            options = self._check_options(parameter, path)
            default = parameter.default
            if default is None:
                continue
            if isinstance(default, RelativeDate):
                if parameter.type not in {"date", "datetime"}:
                    self.error(
                        f"{path}.default",
                        "Padrão relativo (como “início do mês”) só vale para datas.",
                    )
                elif parameter.multiple:
                    self.error(
                        f"{path}.default",
                        "Padrão relativo não vale para parâmetros de vários valores.",
                    )
                continue
            values = default if isinstance(default, list) else [default]
            if isinstance(parameter.default, list) != parameter.multiple:
                self.error(
                    f"{path}.default",
                    "O valor padrão precisa ser uma lista quando o parâmetro aceita vários valores"
                    " (e um valor só quando não aceita).",
                )
                continue
            for value in values:
                problem = _value_problem(parameter.type, value)
                if problem:
                    self.error(f"{path}.default", f"O valor padrão “{value}” {problem}.")
                elif options is not None and value not in options:
                    self.error(
                        f"{path}.default", f"O valor padrão “{value}” não está entre as opções."
                    )

    def _check_options(self, parameter: Parameter, path: str) -> set[Any] | None:
        """Valores das opções fixas (None se o parâmetro não tem opções)."""
        if parameter.options is None:
            return None
        if parameter.type not in {"text", "integer"}:
            self.error(f"{path}.options", "Opções fixas valem para texto e número inteiro.")
            return None
        values: set[Any] = set()
        for index, option in enumerate(parameter.options):
            item_path = f"{path}.options[{index}].value"
            problem = _value_problem(parameter.type, option.value)
            if problem:
                self.error(item_path, f"A opção “{option.value}” {problem}.")
            elif option.value in values:
                self.error(item_path, f"A opção “{option.value}” aparece duas vezes.")
            values.add(option.value)
        return values

    # --- Conjunto de dados --------------------------------------------------------------------

    async def _check_dataset(self, scope: _DatasetScope) -> None:
        dataset, path = scope.dataset, scope.path
        source = await self.session.scalar(
            select(DataSource).where(
                DataSource.id == dataset.source_id,
                DataSource.organization_id == self.organization_id,
            )
        )
        if source is None:
            self.error(f"{path}.source_id", "Fonte de dados não encontrada.")
            scope.ok = False
            return
        tables = {
            (row.schema_name, row.name): row
            for row in await self.session.scalars(
                select(CatalogTable).where(CatalogTable.data_source_id == source.id)
            )
        }
        root = self._table(tables, dataset.root, f"{path}.root")
        if root is None:
            scope.ok = False
            return
        scope.tables[ROOT] = root
        await self._check_joins(scope, tables)

        if not dataset.fields and not dataset.calculated:
            self.error(
                f"{path}.fields",
                "O relatório precisa de pelo menos um campo (ex.: o nome) na tabela.",
            )
        for index, item in enumerate(dataset.fields):
            item_path = f"{path}.fields[{index}]"
            kind = await self._resolve(scope, item.ref, f"{item_path}.ref", display=True)
            self._add_output(scope, item.key, _Output(kind), f"{item_path}.key")
            self._check_format(kind, item.format, f"{item_path}.format")
        for index, calculated in enumerate(dataset.calculated):
            item_path = f"{path}.calculated[{index}]"
            kind = await self._expression(scope, calculated.expr, f"{item_path}.expr", 1)
            if (
                isinstance(calculated.expr, FunctionExpr)
                and calculated.expr.fn in CONDITION_FUNCTIONS
            ):
                self.error(
                    f"{item_path}.expr",
                    "Uma condição sozinha não vira valor: use se(condição; valor se sim; valor se "
                    "não) — ex.: se([Salário] > 5000; “Alto”; “Normal”).",
                )
                kind = None
            self._add_output(scope, calculated.key, _Output(kind), f"{item_path}.key")
            self._check_format(kind, calculated.format, f"{item_path}.format")
        if dataset.filter is not None:
            counter = [0]
            await self._filter(scope, dataset.filter, f"{path}.filter", 1, counter)

        for index, sort in enumerate(dataset.sort):
            self._row_output(scope, sort.key, f"{path}.sort[{index}].key", "ordenar")
        if len(set(dataset.group_by)) != len(dataset.group_by):
            self.error(f"{path}.group_by", "O mesmo campo aparece duas vezes no agrupamento.")
        for index, key in enumerate(dataset.group_by):
            self._row_output(scope, key, f"{path}.group_by[{index}]", "agrupar")
        for index in range(len(dataset.aggregates)):
            self._check_aggregate(scope, index)

        for join in dataset.joins:
            if join.key not in scope.used_joins:
                self.warn(path, f"A junção “{join.key}” não é usada por nenhum campo ou filtro.")

    def _table(
        self, tables: dict[tuple[str, str], CatalogTable], ref: TableRef, path: str
    ) -> CatalogTable | None:
        table = tables.get((ref.schema_, ref.table))
        full = f"{ref.schema_}.{ref.table}"
        if table is None:
            self.error(path, f"A tabela {full} não está no catálogo desta fonte.")
        elif table.removed_at is not None:
            self.error(path, f"A tabela {shown_name(table)} ({full}) não existe mais no banco.")
        elif not table.enabled:
            self.error(
                path,
                f"A tabela {shown_name(table)} está marcada para não ser usada nos relatórios.",
            )
        else:
            return table
        return None

    async def _check_joins(
        self, scope: _DatasetScope, tables: dict[tuple[str, str], CatalogTable]
    ) -> None:
        dataset = scope.dataset
        root = scope.tables[ROOT]
        relationships = list(
            await self.session.scalars(
                select(CatalogRelationship).where(
                    CatalogRelationship.data_source_id == root.data_source_id,
                    CatalogRelationship.removed_at.is_(None),
                )
            )
        )
        for index, join in enumerate(dataset.joins):
            path = f"{scope.path}.joins[{index}]"
            if join.key == ROOT or join.key in scope.tables:
                self.error(
                    f"{path}.key", f"Já existe outra tabela chamada “{join.key}” neste conjunto."
                )
                continue
            origin = scope.tables.get(join.source)
            if origin is None:
                self.error(
                    f"{path}.source",
                    f"A junção parte de “{join.source}”, que não foi declarada antes dela.",
                )
                continue
            target = self._table(tables, join.table, f"{path}.table")
            if target is None:
                continue
            rel = next(
                (
                    r
                    for r in relationships
                    if r.from_table_id == origin.id
                    and r.to_table_id == target.id
                    and sorted(r.from_columns) == sorted(join.via)
                ),
                None,
            )
            via = ", ".join(join.via)
            if rel is None:
                self.error(
                    path,
                    f"Não há ligação de {shown_name(origin)} para {shown_name(target)} pelo(s) "
                    f"campo(s) {via}. Crie a ligação no catálogo da fonte.",
                )
                continue
            described = f"de {shown_name(origin)} para {shown_name(target)} ({via})"
            if not rel.enabled:
                self.error(path, f"A ligação {described} está desligada no catálogo.")
                continue
            if await self._broken(rel, origin, target):
                self.error(
                    path, f"A ligação {described} está quebrada: algum campo não existe mais."
                )
                continue
            scope.tables[join.key] = target
            if join.source != ROOT:
                scope.used_joins.add(join.source)

    async def _columns_of(self, table: CatalogTable) -> dict[str, CatalogColumn]:
        if table.id not in self._columns:
            self._columns[table.id] = {
                column.name: column
                for column in await self.session.scalars(
                    select(CatalogColumn).where(CatalogColumn.table_id == table.id)
                )
            }
        return self._columns[table.id]

    async def _broken(
        self, rel: CatalogRelationship, origin: CatalogTable, target: CatalogTable
    ) -> bool:
        origin_columns = await self._columns_of(origin)
        target_columns = await self._columns_of(target)
        for names, columns in (
            (rel.from_columns, origin_columns),
            (rel.to_columns, target_columns),
        ):
            for name in names:
                column = columns.get(name)
                if column is None or column.removed_at is not None:
                    return True
        return False

    async def _resolve(
        self, scope: _DatasetScope, ref: FieldRef, path: str, *, display: bool = False
    ) -> str | None:
        """Tipo lógico do campo, ou None (com o erro apontado)."""
        table = scope.tables.get(ref.table)
        if table is None:
            if scope.ok and not any(join.key == ref.table for join in scope.dataset.joins):
                self.error(
                    f"{path}.table",
                    f"“{ref.table}” não é a tabela principal (root) nem uma junção deste conjunto.",
                )
            return None
        if ref.table != ROOT:
            scope.used_joins.add(ref.table)
        column = (await self._columns_of(table)).get(ref.column)
        where = shown_name(table)
        if column is None:
            self.error(f"{path}.column", f"O campo {ref.column} não existe em {where}.")
        elif column.removed_at is not None:
            self.error(f"{path}.column", f"O campo {shown_name(column)} não existe mais no banco.")
        elif not column.enabled:
            self.error(
                f"{path}.column",
                f"O campo {shown_name(column)} ({where}) está marcado para não ser usado nos "
                "relatórios.",
            )
        elif column.logical_type == "binary":
            self.error(
                f"{path}.column", f"O campo {shown_name(column)} é um arquivo e não pode ser usado."
            )
        elif column.logical_type == "other" and not display:
            self.error(
                f"{path}.column",
                f"O campo {shown_name(column)} tem um tipo que só pode ser mostrado, não usado em "
                "filtros ou cálculos.",
            )
        else:
            return column.logical_type
        return None

    def _add_output(self, scope: _DatasetScope, key: str, output: _Output, path: str) -> None:
        if key in scope.outputs:
            self.error(path, f"Já existe outro campo, cálculo ou total “{key}” neste conjunto.")
        else:
            scope.outputs[key] = output

    def _row_output(self, scope: _DatasetScope, key: str, path: str, action: str) -> _Output | None:
        output = scope.outputs.get(key)
        if output is None:
            if scope.ok:
                self.error(path, f"“{key}” não é um campo nem um cálculo deste conjunto.")
            return None
        if output.aggregate_scope is not None:
            self.error(path, f"Não dá para {action} por um total (“{key}”).")
            return None
        return output

    def _check_format(self, kind: str | None, fmt: str | None, path: str) -> None:
        if kind is None or fmt is None:
            return
        if fmt not in FORMATS_BY_TYPE.get(kind, {"text"}):
            self.error(path, f"O formato “{fmt}” não serve para {TYPE_LABELS[kind]}.")

    def _check_aggregate(self, scope: _DatasetScope, index: int) -> None:
        aggregate = scope.dataset.aggregates[index]
        path = f"{scope.path}.aggregates[{index}]"
        kind: str | None = "integer"
        if aggregate.of is None:
            if aggregate.fn != "count":
                self.error(f"{path}.of", "Informe qual campo somar, calcular a média etc.")
                kind = None
        else:
            output = self._row_output(scope, aggregate.of, f"{path}.of", "totalizar")
            of_kind = output.kind if output else None
            if of_kind is not None and aggregate.fn in {"sum", "avg"} and of_kind not in _NUMBERS:
                self.error(
                    f"{path}.fn",
                    f"Soma e média só valem para números; “{aggregate.of}” é "
                    f"{TYPE_LABELS[of_kind]}.",
                )
                kind = None
            elif (
                of_kind is not None
                and aggregate.fn in {"min", "max"}
                and of_kind in {"boolean", "other"}
            ):
                self.error(f"{path}.fn", f"Maior e menor não valem para {TYPE_LABELS[of_kind]}.")
                kind = None
            elif aggregate.fn in {"sum", "min", "max"}:
                kind = of_kind
            elif aggregate.fn == "avg":
                kind = "decimal"
        if aggregate.scope == "group" and not scope.dataset.group_by:
            self.error(f"{path}.scope", "Total por grupo precisa de um agrupamento no conjunto.")
        self._add_output(scope, aggregate.key, _Output(kind, aggregate.scope), f"{path}.key")
        self._check_format(kind, aggregate.format, f"{path}.format")

    # --- Filtros ------------------------------------------------------------------------------

    async def _filter(
        self, scope: _DatasetScope, group: FilterGroup, path: str, depth: int, counter: list[int]
    ) -> None:
        if depth > MAX_FILTER_DEPTH:
            self.error(path, f"Os filtros podem ter no máximo {MAX_FILTER_DEPTH} níveis de grupos.")
            return
        for index, item in enumerate(group.items):
            item_path = f"{path}.items[{index}]"
            if isinstance(item, FilterGroup):
                await self._filter(scope, item, item_path, depth + 1, counter)
                continue
            counter[0] += 1
            if counter[0] == MAX_FILTER_CONDITIONS + 1:
                self.error(item_path, f"Use no máximo {MAX_FILTER_CONDITIONS} condições de filtro.")
            await self._condition(scope, item, item_path)

    async def _condition(self, scope: _DatasetScope, condition: Condition, path: str) -> None:
        # O parâmetro conta como usado mesmo se a condição tem problema (ex.: o campo foi desligado
        # no catálogo): senão o aviso “não é usado” levaria a apagar uma pergunta que serve.
        params = condition.param if isinstance(condition.param, list) else [condition.param]
        self.used_parameters.update(key for key in params if key in self.parameters)
        if condition.field is not None:
            kind = await self._resolve(scope, condition.field, f"{path}.field")
        else:
            kind = self._calc_kind(scope, condition.calc or "", f"{path}.calc")
        if kind is None:
            return
        operator = condition.operator
        label = OPERATOR_LABELS[operator]
        if operator not in OPERATORS_BY_TYPE.get(kind, set()):
            allowed = sorted(OPERATORS_BY_TYPE.get(kind, set()), key=list(OPERATOR_LABELS).index)
            options = ", ".join(f"“{OPERATOR_LABELS[o]}”" for o in allowed)
            self.error(
                f"{path}.operator",
                f"“{label}” não vale para {TYPE_LABELS[kind]}. Use: {options}.",
            )
            return

        arity = 0 if operator in _EMPTY else 2 if operator == "between" else None
        if condition.param is not None:
            self._condition_params(condition, kind, arity, path)
            return
        value = condition.value
        if arity == 0:
            if value is not None:
                self.error(f"{path}.value", f"“{label}” não usa valor.")
            return
        if value is None:
            self.error(f"{path}.value", f"Informe o valor (ou um parâmetro) para “{label}”.")
            return
        if operator == "between":
            if not isinstance(value, list) or len(value) != 2:
                self.error(f"{path}.value", "“entre” precisa de dois valores: o inicial e o final.")
                return
            values = value
        elif operator == "in_list":
            if not isinstance(value, list) or not value:
                self.error(f"{path}.value", "“está na lista” precisa de uma lista de valores.")
                return
            if len(value) > MAX_LIST_VALUES:
                self.error(
                    f"{path}.value", f"A lista pode ter no máximo {MAX_LIST_VALUES} valores."
                )
                return
            values = value
        elif isinstance(value, list):
            self.error(f"{path}.value", f"“{label}” usa um valor só, não uma lista.")
            return
        else:
            values = [value]
        for item in values:
            if isinstance(item, RelativeDate):
                if kind not in _DATES:
                    self.error(f"{path}.value", "Data relativa (como “hoje”) só vale para datas.")
                    return
                continue
            problem = _value_problem(kind, item)
            if problem:
                self.error(f"{path}.value", f"O valor “{item}” {problem}.")
                return
        if operator in {"contains", "starts_with", "ends_with"} and values == [""]:
            self.error(f"{path}.value", f"Informe o texto para “{label}”.")

    def _calc_kind(self, scope: _DatasetScope, key: str, path: str) -> str | None:
        """O tipo de um cálculo do conjunto, para filtrar por ele."""
        if not any(item.key == key for item in scope.dataset.calculated):
            self.error(path, f"O cálculo “{key}” não existe neste conjunto de dados.")
            return None
        output = scope.outputs.get(key)
        return output.kind if output is not None else None  # sem tipo: erro já apontado

    def _condition_params(
        self, condition: Condition, kind: str, arity: int | None, path: str
    ) -> None:
        label = OPERATOR_LABELS[condition.operator]
        param = condition.param
        keys = param if isinstance(param, list) else [param] if param is not None else []
        if arity == 0:
            self.error(f"{path}.param", f"“{label}” não usa parâmetro.")
            return
        if condition.operator == "between" and len(keys) != 2:
            self.error(f"{path}.param", "“entre” precisa de dois parâmetros: o inicial e o final.")
            return
        if condition.operator != "between" and len(keys) != 1:
            self.error(f"{path}.param", f"“{label}” usa um parâmetro só.")
            return
        for key in keys:
            parameter = self._parameter(key, f"{path}.param")
            if parameter is None:
                continue
            if not _compatible(kind, parameter.type):
                self.error(
                    f"{path}.param",
                    f"O parâmetro “{parameter.label}” é {TYPE_LABELS[parameter.type]}, mas o campo "
                    f"é {TYPE_LABELS[kind]}.",
                )
            elif condition.operator == "in_list" and not parameter.multiple:
                self.error(
                    f"{path}.param",
                    f"“está na lista” precisa de um parâmetro que aceite vários valores "
                    f"(“{parameter.label}” aceita um só).",
                )
            elif condition.operator != "in_list" and parameter.multiple:
                self.error(
                    f"{path}.param",
                    f"O parâmetro “{parameter.label}” aceita vários valores; use “está na lista”.",
                )

    def _parameter(self, key: str, path: str) -> Parameter | None:
        parameter = self.parameters.get(key)
        if parameter is None:
            self.error(path, f"O parâmetro “{key}” não foi declarado.")
        else:
            self.used_parameters.add(key)
        return parameter

    # --- Cálculos -----------------------------------------------------------------------------

    async def _expression(
        self, scope: _DatasetScope, expr: Expr, path: str, depth: int
    ) -> str | None:
        if depth > MAX_EXPRESSION_DEPTH:
            self.error(path, f"O cálculo pode ter no máximo {MAX_EXPRESSION_DEPTH} níveis.")
            return None
        if isinstance(expr, FieldExpr):
            return await self._resolve(scope, expr.field, f"{path}.field")
        if isinstance(expr, ParamExpr):
            parameter = self._parameter(expr.param, f"{path}.param")
            if parameter is not None and parameter.multiple:
                self.error(f"{path}.param", "Cálculos não usam parâmetros de vários valores.")
                return None
            return parameter.type if parameter else None
        if isinstance(expr, ValueExpr):
            value = expr.value
            if isinstance(value, bool):
                return "boolean"
            if isinstance(value, int):
                return "integer"
            if isinstance(value, float):
                return "decimal"
            return (
                "date"
                if _ISO_DATE.match(value) and _value_problem("date", value) is None
                else "text"
            )
        kinds = [
            await self._expression(scope, arg, f"{path}.args[{index}]", depth + 1)
            for index, arg in enumerate(expr.args)
        ]
        return self._function(expr, kinds, path)

    def _function(self, expr: FunctionExpr, kinds: list[str | None], path: str) -> str | None:
        fn = expr.fn
        arity = {
            "add": (2, 2),
            "subtract": (2, 2),
            "multiply": (2, 2),
            "divide": (2, 2),
            "round": (2, 2),
            "coalesce": (2, 10),
            "concat": (2, 10),
            "upper": (1, 1),
            "lower": (1, 1),
            "trim": (1, 1),
            "today": (0, 0),
            "year": (1, 1),
            "month": (1, 1),
            "day": (1, 1),
            "add_years": (2, 2),
            "add_months": (2, 2),
            "next_anniversary": (1, 1),
            "interval_text": (2, 2),
            "add_days": (2, 2),
            "weekday_name": (1, 1),
            "month_name": (1, 1),
            "format_date": (2, 2),
            "first_word": (1, 1),
            "last_word": (1, 1),
            "text_before": (2, 2),
            "text_after": (2, 2),
            "remove_accents": (1, 1),
            "replace": (3, 3),
            "if": (3, 3),
            "eq": (2, 2),
            "ne": (2, 2),
            "gt": (2, 2),
            "lt": (2, 2),
            "ge": (2, 2),
            "le": (2, 2),
            "and": (2, 10),
            "or": (2, 10),
            "not": (1, 1),
            "is_empty": (1, 1),
            "abs": (1, 1),
            "left": (2, 2),
            "right": (2, 2),
            "length": (1, 1),
            "days_between": (2, 2),
            "months_between": (2, 2),
            "years_between": (2, 2),
        }[fn]
        low, high = arity
        if not low <= len(kinds) <= high:
            expected = str(low) if low == high else f"de {low} a {high}"
            self.error(f"{path}.args", f"A função {fn} recebe {expected} argumento(s).")
            return None
        if any(kind is None for kind in kinds):
            return None  # erro já apontado num argumento
        known = [kind for kind in kinds if kind is not None]

        def expect(allowed: Iterable[str], what: str) -> bool:
            for index, kind in enumerate(known):
                if kind not in allowed:
                    self.error(
                        f"{path}.args[{index}]",
                        f"A função {fn} espera {what}, mas recebeu {TYPE_LABELS[kind]}.",
                    )
                    return False
            return True

        if fn in {"add", "subtract", "multiply", "divide"}:
            if not expect(_NUMBERS, "números"):
                return None
            return "integer" if fn != "divide" and all(k == "integer" for k in known) else "decimal"
        if fn == "round":
            digits = expr.args[1]
            if not (
                isinstance(digits, ValueExpr)
                and isinstance(digits.value, int)
                and not isinstance(digits.value, bool)
                and 0 <= digits.value <= 6
            ):
                self.error(f"{path}.args[1]", "As casas decimais do arredondamento vão de 0 a 6.")
                return None
            return "decimal" if expect(_NUMBERS, "números") else None
        if fn == "coalesce":
            first = known[0]
            for index, kind in enumerate(known[1:], start=1):
                if not _compatible(first, kind):
                    self.error(
                        f"{path}.args[{index}]",
                        f"Todos os valores de coalesce precisam ser do mesmo tipo "
                        f"({TYPE_LABELS[first]}).",
                    )
                    return None
            return first
        if fn == "concat":
            # Número inteiro vira texto igual em todos os bancos (“15”); data e decimal não (cada
            # banco escreve de um jeito), então ficam de fora.
            return "text" if expect({"text", "integer"}, "textos ou números inteiros") else None
        if fn == "next_anniversary":
            return "date" if expect(_DATES, "uma data") else None
        if fn == "interval_text":
            return "text" if expect(_DATES, "datas") else None
        if fn in {"weekday_name", "month_name"}:
            return "text" if expect(_DATES, "uma data") else None
        if fn == "format_date":
            pattern = expr.args[1]
            if not (isinstance(pattern, ValueExpr) and pattern.value in DATE_PATTERNS):
                shown = ", ".join(f"“{p}”" for p in DATE_PATTERNS)
                self.error(f"{path}.args[1]", f"O jeito de escrever a data é um destes: {shown}.")
                return None
            if known[0] not in _DATES:
                self.error(
                    f"{path}.args[0]",
                    f"A função format_date espera uma data, mas recebeu {TYPE_LABELS[known[0]]}.",
                )
                return None
            return "text"
        if fn in {"first_word", "last_word", "remove_accents", "text_before", "text_after"}:
            return "text" if expect({"text"}, "texto") else None
        if fn == "replace":
            return "text" if expect({"text"}, "textos") else None
        if fn in {"upper", "lower", "trim"}:
            return "text" if expect({"text"}, "texto") else None
        if fn == "today":
            return "date"
        if fn in {"eq", "ne", "gt", "lt", "ge", "le"}:
            first, second = known
            if not _compatible(first, second):
                self.error(
                    f"{path}.args[1]",
                    f"Não dá para comparar {TYPE_LABELS[first]} com {TYPE_LABELS[second]}.",
                )
                return None
            if fn not in {"eq", "ne"} and first in {"boolean", "binary", "other"}:
                self.error(f"{path}.args[0]", f"Não dá para ver se {TYPE_LABELS[first]} é maior.")
                return None
            return "boolean"
        if fn in {"and", "or", "not"}:
            return "boolean" if expect({"boolean"}, "condições") else None
        if fn == "is_empty":
            return "boolean"
        if fn == "if":
            condition, yes, no = known
            if condition != "boolean":
                self.error(
                    f"{path}.args[0]",
                    "O primeiro argumento do se(…) precisa ser uma condição "
                    "(ex.: [Salário] > 5000).",
                )
                return None
            if not _compatible(yes, no):
                self.error(
                    f"{path}.args[2]",
                    f"Os dois resultados do se(…) precisam ser do mesmo tipo: um é "
                    f"{TYPE_LABELS[yes]}, o outro {TYPE_LABELS[no]}.",
                )
                return None
            return "decimal" if {yes, no} == {"integer", "decimal"} else yes
        if fn == "abs":
            return known[0] if expect(_NUMBERS, "um número") else None
        if fn in {"left", "right"}:
            text, count = known
            if text != "text":
                self.error(
                    f"{path}.args[0]",
                    f"A função {fn} espera um texto, mas recebeu {TYPE_LABELS[text]}.",
                )
                return None
            if count != "integer":
                self.error(f"{path}.args[1]", f"A função {fn} espera a quantidade de letras.")
                return None
            return "text"
        if fn == "length":
            return "integer" if expect({"text"}, "um texto") else None
        if fn in {"add_years", "add_months", "add_days"}:
            date_kind, count_kind = known
            if date_kind not in _DATES:
                self.error(
                    f"{path}.args[0]",
                    f"A função {fn} espera uma data, mas recebeu {TYPE_LABELS[date_kind]}.",
                )
                return None
            if count_kind != "integer":
                unit = {"add_years": "anos", "add_months": "meses", "add_days": "dias"}[fn]
                self.error(
                    f"{path}.args[1]",
                    f"A função {fn} espera um número inteiro de {unit}, mas recebeu "
                    f"{TYPE_LABELS[count_kind]}.",
                )
                return None
            return "date"
        # year, month, day, *_between
        return "integer" if expect(_DATES, "datas") else None

    # --- Layout -------------------------------------------------------------------------------

    def _check_layout(self, definition: ReportDefinition) -> None:
        if definition.page.watermark is not None:
            self.images.append(("page.watermark", definition.page.watermark.image_id))
        layout = definition.layout
        for area in ("header", "body", "footer"):
            for index, block in enumerate(getattr(layout, area)):
                path = f"layout.{area}[{index}]"
                if area != "body" and isinstance(
                    block, DataTableBlock | RecordSectionBlock | ChartBlock
                ):
                    self.error(
                        path, "Tabelas de dados, fichas e gráficos ficam no corpo do relatório."
                    )
                    continue
                self._block(block, path, section=None)

    def _scope(self, key: str, path: str) -> _DatasetScope | None:
        scope = self.scopes.get(key)
        if scope is None:
            self.error(path, f"O conjunto de dados “{key}” não foi declarado.")
            return None
        return scope if scope.ok else None

    def _block(self, block: Any, path: str, section: str | None) -> None:
        if isinstance(block, HeadingBlock | ParagraphBlock):
            for index, inline in enumerate(block.content):
                self._inline(inline, f"{path}.content[{index}]", section)
        elif isinstance(block, DataTableBlock):
            self._data_table(block, path)
        elif isinstance(block, RecordSectionBlock):
            if self._scope(block.dataset, f"{path}.dataset") is None:
                return
            for index, child in enumerate(block.content):
                self._block(child, f"{path}.content[{index}]", block.dataset)
        elif isinstance(block, ImageBlock):
            self.images.append((path, block.image_id))
        elif isinstance(block, ChartBlock):
            self._chart(block, path)

    def _chart(self, block: ChartBlock, path: str) -> None:
        scope = self._scope(block.dataset, f"{path}.dataset")
        if scope is None:
            return
        if not scope.dataset.group_by:
            self.error(
                f"{path}.value",
                "O gráfico mostra os totais de cada grupo: agrupe o relatório antes "
                "(ex.: por departamento).",
            )
            return
        output = scope.outputs.get(block.value)
        if output is None or output.aggregate_scope not in {"group", "both"}:
            self.error(
                f"{path}.value",
                "O valor do gráfico precisa ser um total por grupo (ex.: a quantidade em cada "
                "departamento).",
            )

    async def _check_images(self) -> None:
        """Imagens precisam existir na biblioteca da organização (arquivadas ainda aparecem)."""
        if not self.images:
            return
        found = {
            image_id: archived
            for image_id, archived in (
                await self.session.execute(
                    select(OrganizationImage.id, OrganizationImage.archived_at).where(
                        OrganizationImage.organization_id == self.organization_id,
                        OrganizationImage.id.in_({image_id for _, image_id in self.images}),
                    )
                )
            ).all()
        }
        for path, image_id in self.images:
            if image_id not in found:
                self.error(f"{path}.image_id", "A imagem não existe na biblioteca da organização.")
            elif found[image_id] is not None:
                self.warn(
                    f"{path}.image_id",
                    "A imagem foi removida da biblioteca, mas continua aparecendo neste relatório.",
                )

    def _data_table(self, block: DataTableBlock, path: str) -> None:
        scope = self._scope(block.dataset, f"{path}.dataset")
        if scope is None:
            return
        if not block.columns and not block.summary:
            self.error(f"{path}.columns", "A tabela precisa de pelo menos uma coluna.")
        for index, column in enumerate(block.columns):
            output = self._row_output(
                scope, column.key, f"{path}.columns[{index}].key", "mostrar em coluna"
            )
            if output:
                self._check_format(output.kind, column.format, f"{path}.columns[{index}].format")
                for rule, highlight in enumerate(column.highlights):
                    self._highlight(
                        highlight, output.kind, f"{path}.columns[{index}].highlights[{rule}]"
                    )
        if block.page_per_group and (block.summary or not scope.dataset.group_by):
            self.error(
                f"{path}.page_per_group",
                "Uma página por grupo precisa de agrupamento e da lista de registros.",
            )
        widths = [column.width_pct for column in block.columns if column.width_pct is not None]
        if sum(widths) > 100:
            self.error(f"{path}.columns", "As larguras das colunas somam mais de 100% da tabela.")
        shown = {column.key for column in block.columns} | {share.key for share in block.shares}
        if block.summary:
            shown |= set(block.group_subtotals)
        shares = {share.key for share in block.shares}
        for index, key in enumerate(block.bars):
            output = scope.outputs.get(key)
            if key not in shown:
                self.error(
                    f"{path}.bars[{index}]", "A barra de dados precisa de uma coluna da tabela."
                )
            elif key not in shares and (
                output is None or output.kind not in {"integer", "decimal"}
            ):
                self.error(f"{path}.bars[{index}]", "A barra de dados só vale para números.")
        for name, allowed, label in (
            ("group_subtotals", {"group", "both"}, "subtotal de grupo"),
            ("totals", {"report", "both"}, "total geral"),
        ):
            for index, key in enumerate(getattr(block, name)):
                output = scope.outputs.get(key)
                item_path = f"{path}.{name}[{index}]"
                if output is None or output.aggregate_scope is None:
                    self.error(item_path, f"“{key}” não é um total deste conjunto.")
                elif output.aggregate_scope not in allowed:
                    self.error(item_path, f"O total “{key}” não está configurado como {label}.")
                elif name == "group_subtotals" and not scope.dataset.group_by:
                    self.error(
                        item_path, "Subtotais de grupo precisam de um agrupamento no conjunto."
                    )
        if block.pivot:
            if not block.summary or len(scope.dataset.group_by) < 2:
                self.error(
                    f"{path}.pivot",
                    "A matriz precisa de “só os totais de cada grupo” e de dois agrupamentos (o "
                    "último vira as colunas).",
                )
            crossed = block.pivot_value or next(iter(block.group_subtotals), None)
            if crossed is None or crossed not in block.group_subtotals:
                self.error(f"{path}.pivot_value", "Escolha o total que vai em cada cruzamento.")
            if block.shares or block.page_per_group:
                self.error(
                    f"{path}.pivot",
                    "A matriz não tem percentuais nem uma página por grupo.",
                )
        elif block.pivot_change:
            self.error(f"{path}.pivot_change", "Comparar colunas só vale na matriz.")
        if (block.group_filter or block.group_order) and not block.summary:
            self.error(
                f"{path}.group_filter",
                "Filtrar ou ordenar os grupos pelos totais só vale com “só os totais de cada "
                "grupo”.",
            )
        subtotals = set(block.group_subtotals)
        for index, condition in enumerate(block.group_filter):
            item_path = f"{path}.group_filter[{index}]"
            if condition.key not in subtotals:
                self.error(f"{item_path}.key", f"“{condition.key}” não é um total por grupo.")
                continue
            values = condition.value if isinstance(condition.value, list) else [condition.value]
            between = condition.operator == "between"
            if between != isinstance(condition.value, list) or (between and len(values) != 2):
                self.error(
                    f"{item_path}.value",
                    "“entre” usa dois valores (de, até); as outras comparações, um só.",
                )
                continue
            kind = scope.outputs[condition.key].kind if condition.key in scope.outputs else None
            for value in values:
                problem = _value_problem(kind or "decimal", value)
                if problem:
                    self.error(f"{item_path}.value", f"O valor “{value}” {problem}.")
                    break
        aggregates = {a.key: a for a in scope.dataset.aggregates}
        for index, share in enumerate(block.shares):
            self._share(scope, block, share, f"{path}.shares[{index}]", aggregates)
        if block.group_order is not None and block.group_order.key not in subtotals:
            self.error(
                f"{path}.group_order.key", f"“{block.group_order.key}” não é um total por grupo."
            )
        if block.summary:
            if not scope.dataset.group_by:
                self.error(
                    f"{path}.summary",
                    "Para mostrar só os totais, agrupe os registros (ex.: por departamento).",
                )
            elif not block.group_subtotals:
                self.error(
                    f"{path}.summary",
                    "Para mostrar só os totais, inclua um total por grupo (ex.: a quantidade).",
                )

    def _highlight(self, highlight: Highlight, kind: str | None, path: str) -> None:
        """A regra de cor da coluna serve para o tipo do campo e tem os valores certos."""
        operator, value = highlight.operator, highlight.value
        if kind is None:
            return
        if operator == "contains" and kind != "text":
            self.error(f"{path}.operator", "“contém” só vale para texto.")
            return
        if operator in {
            "greater_than",
            "less_than",
            "greater_or_equal",
            "less_or_equal",
            "between",
        } and kind in {"text", "boolean", "other"}:
            self.error(f"{path}.operator", "Maior e menor só valem para números e datas.")
            return
        if operator == "is_empty":
            if value is not None:
                self.error(f"{path}.value", "“está vazio” não usa valor.")
            return
        values = value if isinstance(value, list) else [value]
        if (operator == "between") != isinstance(value, list) or (
            operator == "between" and len(values) != 2
        ):
            self.error(f"{path}.value", "“entre” usa dois valores; as outras comparações, um.")
            return
        for item in values:
            problem = _value_problem(kind, item) if item is not None else "precisa ser informado"
            if problem:
                self.error(f"{path}.value", f"O valor “{item}” {problem}.")
                return

    def _share(
        self,
        scope: _DatasetScope,
        block: DataTableBlock,
        share: ShareColumn,
        path: str,
        aggregates: dict[str, Aggregate],
    ) -> None:
        if share.key in scope.outputs or [s.key for s in block.shares].count(share.key) > 1:
            self.error(f"{path}.key", f"Já existe outro campo ou coluna “{share.key}”.")
        aggregate = aggregates.get(share.total)
        if aggregate is None:
            self.error(f"{path}.total", f"“{share.total}” não é um total deste conjunto.")
            return
        allowed = {"sum", "count"} if block.summary else {"sum"}
        if aggregate.fn not in allowed:
            what = "soma ou quantidade" if block.summary else "soma"
            self.error(f"{path}.total", f"O percentual é sobre um total de {what}.")
            return
        if block.summary and share.key and share.total not in block.group_subtotals:
            self.error(f"{path}.total", "Na tabela de totais, use um dos totais por grupo.")
        if share.within == "group":
            if block.summary:
                self.error(
                    f"{path}.within",
                    "Na tabela de totais, o percentual é sobre o total geral (within: report).",
                )
            elif not scope.dataset.group_by:
                self.error(f"{path}.within", "Percentual do grupo precisa de um agrupamento.")
            elif aggregate.scope == "report":
                self.error(f"{path}.total", "O total precisa ser calculado também por grupo.")
        elif aggregate.scope == "group":
            self.error(f"{path}.total", "O total precisa ser calculado também no relatório.")

    def _inline(self, inline: Any, path: str, section: str | None) -> None:
        if isinstance(inline, FieldInline):
            if section is None:
                self.error(
                    path,
                    "Campos de um registro só podem aparecer dentro de uma ficha (repetida por "
                    "registro). Fora dela, use um total.",
                )
                return
            if inline.dataset != section:
                self.error(
                    f"{path}.dataset", f"Dentro desta ficha, use campos do conjunto “{section}”."
                )
                return
            scope = self._scope(inline.dataset, f"{path}.dataset")
            if scope is not None:
                output = self._row_output(scope, inline.key, f"{path}.key", "mostrar")
                if output:
                    self._check_format(output.kind, inline.format, f"{path}.format")
        elif isinstance(inline, AggregateInline):
            scope = self._scope(inline.dataset, f"{path}.dataset")
            if scope is None:
                return
            output = scope.outputs.get(inline.key)
            if output is None or output.aggregate_scope is None:
                self.error(
                    f"{path}.key", f"“{inline.key}” não é um total do conjunto “{inline.dataset}”."
                )
            elif output.aggregate_scope == "group":
                self.error(
                    f"{path}.key",
                    f"O total “{inline.key}” é só por grupo; aqui vale o total geral.",
                )
            else:
                self._check_format(output.kind, inline.format, f"{path}.format")
        elif isinstance(inline, ParameterInline):
            parameter = self._parameter(inline.key, f"{path}.key")
            if parameter is not None:
                self._check_format(parameter.type, inline.format, f"{path}.format")
        elif isinstance(inline, CurrentDateInline):
            return


def summary_only_datasets(definition: ReportDefinition) -> set[str]:
    """Conjuntos que só aparecem em tabelas de totais por grupo (`summary`) e gráficos: não
    precisam das linhas, só das consultas de totais."""
    summary: set[str] = set()
    rows: set[str] = set()

    def visit(blocks: Iterable[Any]) -> None:
        for block in blocks:
            if isinstance(block, DataTableBlock):
                (summary if block.summary else rows).add(block.dataset)
            elif isinstance(block, ChartBlock):
                summary.add(block.dataset)
            elif isinstance(block, RecordSectionBlock):
                rows.add(block.dataset)
                visit(block.content)
            elif isinstance(block, HeadingBlock | ParagraphBlock):
                rows.update(i.dataset for i in block.content if isinstance(i, FieldInline))

    layout = definition.layout
    visit([*layout.header, *layout.body, *layout.footer])
    return summary - rows


def datasets_in_layout(definition: ReportDefinition) -> set[str]:
    """Conjuntos de dados que aparecem no layout (os únicos que precisam ser buscados)."""
    used: set[str] = set()

    def visit(blocks: Iterable[Any]) -> None:
        for block in blocks:
            if isinstance(block, DataTableBlock | RecordSectionBlock | ChartBlock):
                used.add(block.dataset)
            if isinstance(block, RecordSectionBlock):
                visit(block.content)
            if isinstance(block, HeadingBlock | ParagraphBlock):
                used.update(
                    inline.dataset
                    for inline in block.content
                    if isinstance(inline, FieldInline | AggregateInline)
                )

    layout = definition.layout
    visit([*layout.header, *layout.body, *layout.footer])
    return used


async def check_definition(
    session: AsyncSession, organization_id: uuid.UUID, payload: Any
) -> tuple[list[Issue], list[Issue]]:
    """(erros, avisos) de um documento de relatório. Sem erros = pode ser salvo e executado."""
    definition, errors = parse_definition(payload)
    if definition is None:
        return errors, []
    checker = DefinitionChecker(session, organization_id)
    await checker.check(definition)
    return checker.errors, checker.warnings
