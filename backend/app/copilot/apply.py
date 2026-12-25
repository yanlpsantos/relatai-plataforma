"""Aplicação das operações do Copilot sobre o documento do relatório — pura, sem IA e sem banco.

Trabalha no JSON do documento (como o editor visual, `frontend/src/features/editor/`), com as
mesmas regras: um campo incluído reaproveita o que já existe no conjunto; ligações viram junções
(reaproveitadas); o que deixa de ser usado sai (campos, junções, perguntas). Atua no conjunto de
dados principal (o primeiro) e na tabela dele no corpo — como o editor.

Cada operação devolve um resumo em português (“Incluir a coluna “Departamento””) para a lista de
confirmação e a auditoria. Problemas viram `OperationError` com uma mensagem que a IA entende e
corrige; a validação completa (catálogo, tipos, permissões) roda depois, no documento final.
"""

import contextlib
import copy
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime, time
from typing import Any

from app.catalog.naming import label_key
from app.copilot.catalog_view import (
    CatalogView,
    ColumnInfo,
    LinkInfo,
    TableInfo,
    TableKey,
    shown_column,
)
from app.copilot.formula import FormulaError, explain, parse_formula
from app.copilot.logos import CompanyLogos, Logo
from app.copilot.operations import (
    AddCalculation,
    AddChart,
    AddColumn,
    AddFilter,
    AddGroupFilter,
    AddHighlight,
    AddLogo,
    AddPageNumber,
    AddShare,
    AddSummaryTable,
    AddText,
    AddTotal,
    AnswerNumber,
    FieldPath,
    KeyOrField,
    MakeRecords,
    MoveColumn,
    Operation,
    OperationError,
    RemoveBlock,
    RemoveColumn,
    RemoveFilter,
    RemoveTotal,
    RemoveWatermark,
    RenameColumn,
    SetBaseTable,
    SetColumnFormat,
    SetDataBars,
    SetFilterLogic,
    SetGrouping,
    SetGroupOrder,
    SetPage,
    SetPagePerGroup,
    SetPivot,
    SetSort,
    SetSummary,
    SetTableStyle,
    SetTitle,
    SetTop,
    SetWatermark,
    UpdateText,
)
from app.reports.definition import ROOT
from app.reports.validation import OPERATOR_LABELS, OPERATORS_BY_TYPE

Doc = dict[str, Any]

KEY_MAX = 40
LABEL_MAX = 120
MAX_COLUMNS = 50
MAX_TOTALS = 10

FORMAT_LABELS = {
    "text": "texto, como está no banco",
    "integer": "número inteiro (1.234)",
    "decimal": "número com 2 casas (1.234,56)",
    "currency_brl": "moeda (R$ 1.234,56)",
    "percent": "percentual (15,3%)",
    "date": "data (31/12/2025)",
    "datetime": "data e hora (31/12/2025 08:30)",
    "time": "hora (08:30)",
    "cpf": "CPF (000.000.000-00)",
    "cnpj": "CNPJ (00.000.000/0000-00)",
    "yes_no": "Sim/Não",
}
FN_NAMES = {
    "count": "Quantidade",
    "count_distinct": "Quantidade de",
    "sum": "Total de",
    "avg": "Média de",
    "min": "Menor",
    "max": "Maior",
}
WHERE_NAMES = {
    "report": "no fim da tabela",
    "group": "em cada grupo",
    "both": "em cada grupo e no fim da tabela",
}
AREA_NAMES = {"header": "cabeçalho", "body": "corpo", "footer": "rodapé"}
BLOCK_NAMES = {
    "heading": "título",
    "paragraph": "texto",
    "data_table": "tabela",
    "record_section": "ficha",
    "page_break": "quebra de página",
    "page_number": "número da página",
    "image": "imagem",
    "chart": "gráfico",
}
_FEMININE = {"tabela", "ficha", "imagem", "quebra de página"}
_EMPTY_OPERATORS = {"is_empty", "is_not_empty"}


def make_key(label: str, taken: Iterable[str]) -> str:
    """“Nome do departamento” → “nome_do_departamento” (chave válida e única), como o editor."""
    used = set(taken)
    base = unicodedata.normalize("NFD", label)
    base = "".join(char for char in base if not unicodedata.combining(char)).lower()
    base = re.sub(r"[^a-z0-9]+", "_", base).strip("_")
    if not re.match(r"^[a-z]", base):
        base = f"c_{base}".rstrip("_")
    base = base[:KEY_MAX]
    if base == ROOT:
        base = "root_1"
    key, number = base, 2
    while key in used:
        suffix = f"_{number}"
        key = f"{base[: KEY_MAX - len(suffix)]}{suffix}"
        number += 1
    return key


def _quote(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return f"“{text if len(text) <= limit else text[: limit - 1] + '…'}”"


def _words(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} e {items[-1]}"


def _min_width(columns: int) -> int:
    return max(1, min(5, 100 // columns))


def fit_widths(raw: list[float]) -> list[int]:
    """Proporções → inteiros que somam 100, nenhum abaixo do mínimo (como o editor)."""
    minimum = _min_width(len(raw))
    total = sum(max(0.0, value) for value in raw) or len(raw)
    widths = [max(minimum, round(max(0.0, value) / total * 100)) for value in raw]
    diff = 100 - sum(widths)
    while diff != 0:
        step = 1 if diff > 0 else -1
        candidates = [(w, i) for i, w in enumerate(widths) if step > 0 or w > minimum]
        if not candidates:
            break
        _, index = (min if step > 0 else max)(candidates)
        widths[index] += step
        diff -= step
    return widths


_DATE_RESULTS = {"today", "add_years", "add_months", "add_days", "next_anniversary"}
_TEXT_RESULTS = {
    "concat",
    "upper",
    "lower",
    "trim",
    "left",
    "right",
    "interval_text",
    "weekday_name",
    "month_name",
    "format_date",
    "first_word",
    "last_word",
    "text_before",
    "text_after",
    "remove_accents",
    "replace",
}


class _Editor:
    def __init__(self, doc: Doc, catalog: CatalogView, logos: CompanyLogos | None = None) -> None:
        self.doc = doc
        self.catalog = catalog
        # As logos das empresas, vindas do banco do relatório.
        self.logos = logos or CompanyLogos()

    def company_logo(self, company: str | None) -> Logo:
        return self.logos.pick(company)

    # --- Leitura ------------------------------------------------------------------------------

    @property
    def dataset(self) -> Doc:
        datasets = self.doc["data"]["datasets"]
        if not datasets:
            raise OperationError("O relatório não tem conjunto de dados.")
        dataset: Doc = datasets[0]
        return dataset

    @property
    def root(self) -> TableInfo:
        root = self.dataset.get("root")
        table = self.catalog.table((root["schema"], root["table"])) if root else None
        if table is None:
            raise OperationError("Escolha antes a tabela base do relatório (set_base_table).")
        return table

    def table_of(self, join_key: str) -> TableInfo | None:
        if join_key == ROOT:
            return self.root
        join = next((j for j in self.dataset.get("joins", []) if j["key"] == join_key), None)
        if join is None:
            return None
        return self.catalog.table((join["table"]["schema"], join["table"]["table"]))

    def fields(self) -> list[Doc]:
        fields: list[Doc] = self.dataset.setdefault("fields", [])
        return fields

    def field(self, key: str) -> Doc | None:
        return next((f for f in self.fields() if f["key"] == key), None)

    def calculated(self, key: str) -> Doc | None:
        return next((c for c in self.dataset.get("calculated", []) if c["key"] == key), None)

    def calculated_all(self) -> list[Doc]:
        items: list[Doc] = self.dataset.get("calculated", [])
        return items

    def aggregate(self, key: str) -> Doc | None:
        return next((a for a in self.dataset.get("aggregates", []) if a["key"] == key), None)

    def output_keys(self) -> list[str]:
        return [
            *(f["key"] for f in self.fields()),
            *(c["key"] for c in self.dataset.get("calculated", [])),
            *(a["key"] for a in self.dataset.get("aggregates", [])),
        ]

    def column_info(self, ref: Doc) -> ColumnInfo | None:
        table = self.table_of(ref["table"])
        return table.columns.get(ref["column"]) if table else None

    def label(self, key: str) -> str:
        """Nome que a pessoa vê para um campo, cálculo ou total do conjunto."""
        if (item := self.field(key)) is not None:
            if item.get("label"):
                return str(item["label"])
            info = self.column_info(item["ref"])
            return info.label if info else str(item["ref"]["column"])
        for item in (self.calculated(key), self.aggregate(key)):
            if item is not None:
                return str(item.get("label") or key)
        return key

    def table(self, *, create: bool = False) -> Doc:
        """A tabela do conjunto principal no corpo (criada no fim, se pedido e se não houver)."""
        body: list[Doc] = self.doc["layout"]["body"]
        key = self.dataset["key"]
        for block in body:
            if block.get("type") == "data_table" and block.get("dataset") == key:
                return block
        if not create:
            raise OperationError("O relatório não tem tabela de dados.")
        table: Doc = {"type": "data_table", "dataset": key, "columns": []}
        body.append(table)
        return table

    def column(self, key: str) -> Doc:
        column: Doc | None = next((c for c in self.table()["columns"] if c["key"] == key), None)
        if column is None:
            keys = ", ".join(c["key"] for c in self.table()["columns"]) or "nenhuma"
            raise OperationError(f"“{key}” não é coluna da tabela. Colunas: {keys}.")
        return column

    def column_title(self, column: Doc) -> str:
        return str(column.get("title") or self.label(column["key"]))

    # --- Campos do catálogo -------------------------------------------------------------------

    def resolve(
        self, path: FieldPath
    ) -> tuple[list[tuple[TableKey, list[str], TableKey]], ColumnInfo, list[str]]:
        """Confere o caminho no catálogo: (passos, coluna, nomes das ligações)."""
        current = self.root
        steps: list[tuple[TableKey, list[str], TableKey]] = []
        names: list[str] = []
        last: LinkInfo | None = None
        for step in path.links:
            target = self.catalog.table(step.table)
            if target is None:
                raise OperationError(f"A tabela “{step.table}” não está no catálogo.")
            link = self.catalog.link(current.key, step.via, target.key)
            if link is None:
                options = [
                    f"{', '.join(item.via)} → {'.'.join(item.target)}"
                    for item in self.catalog.links_from(current.key)
                ]
                hint = f" Ligações de {current.label}: {'; '.join(options)}." if options else ""
                raise OperationError(
                    f"Não há ligação de {current.label} para {target.label} pelo(s) campo(s) "
                    f"{', '.join(step.via)}.{hint}"
                )
            steps.append((current.key, list(link.via), target.key))
            names.append(link.name)
            previous, current, last = current, target, link
        info = current.columns.get(path.column)
        if info is None:
            raise OperationError(
                f"O campo “{path.column}” não existe em {current.label} ({current.ref}) ou não "
                "pode ser usado nos relatórios."
            )
        if last is not None and path.column in last.to:
            # O código da ligação visto do outro lado é o mesmo da tabela de origem: quem pede
            # “por centro de custo” quer o nome, e o código já está na própria tabela.
            own = last.via[last.to.index(path.column)]
            shown = shown_column(current, last.to)
            better = f"use o campo “{shown}” pela mesma ligação" if shown else "use outro campo"
            raise OperationError(
                f"“{path.column}” de {current.label} é só o código da ligação “{last.name}” (o "
                f"mesmo que “{own}” de {previous.label}). Para mostrar, agrupar ou ordenar por "
                f"{current.label}, {better}."
            )
        return steps, info, names

    def ensure_joins(
        self, steps: list[tuple[TableKey, list[str], TableKey]], names: list[str]
    ) -> str:
        joins: list[Doc] = self.dataset.setdefault("joins", [])
        source = ROOT
        for (_, via, target), name in zip(steps, names, strict=True):
            existing = next(
                (
                    j
                    for j in joins
                    if j.get("source", ROOT) == source
                    and sorted(j["via"]) == sorted(via)
                    and (j["table"]["schema"], j["table"]["table"]) == target
                ),
                None,
            )
            if existing is not None:
                source = existing["key"]
                continue
            key = make_key(name, [j["key"] for j in joins])
            joins.append(
                {
                    "key": key,
                    "source": source,
                    "via": via,
                    "table": {"schema": target[0], "table": target[1]},
                }
            )
            source = key
        return source

    def ensure_field(self, path: FieldPath) -> tuple[str, bool]:
        """Chave do campo no conjunto (criado, com as junções, se ainda não existe) e se é novo."""
        steps, info, names = self.resolve(path)
        join = self.ensure_joins(steps, names)
        existing = next(
            (
                f
                for f in self.fields()
                if f["ref"]["table"] == join and f["ref"]["column"] == info.name
            ),
            None,
        )
        if existing is not None:
            return str(existing["key"]), False
        key_label = f"{names[-1]} {info.label}" if names else info.label
        key = make_key(key_label, self.output_keys())
        self.fields().append({"key": key, "ref": {"table": join, "column": info.name}})
        return key, True

    def key_of(self, target: KeyOrField, *, aggregates: bool = False) -> str:
        _one(target)
        if target.field is not None:
            return self.ensure_field(target.field)[0]
        key = str(target.key)
        allowed = [f["key"] for f in self.fields()] + [
            c["key"] for c in self.dataset.get("calculated", [])
        ]
        if aggregates:
            allowed += [a["key"] for a in self.dataset.get("aggregates", [])]
        if key not in allowed:
            raise OperationError(
                f"“{key}” não é um campo do relatório. Campos: {', '.join(allowed) or 'nenhum'}."
            )
        return key

    def logical_type(self, key: str) -> str | None:
        item = self.field(key)
        if item is None:
            calculated = self.calculated(key)
            return self.expr_type(calculated["expr"]) if calculated else None
        info = self.column_info(item["ref"])
        return info.logical_type if info else None

    def expr_type(self, expr: Doc) -> str | None:
        """O tipo do resultado de uma conta (as mesmas regras da validação, sem os erros)."""
        if "field" in expr:
            info = self.column_info(expr["field"])
            return info.logical_type if info else None
        if "value" in expr:
            value = expr["value"]
            if isinstance(value, bool):
                return "boolean"
            if isinstance(value, int):
                return "integer"
            if isinstance(value, float):
                return "decimal"
            return "date" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)) else "text"
        if "param" in expr:
            return None
        fn, args = expr.get("fn", ""), expr.get("args", [])
        kinds = [self.expr_type(arg) for arg in args]
        if fn in _DATE_RESULTS:
            return "date"
        if fn in _TEXT_RESULTS:
            return "text"
        if fn in {"add", "subtract", "multiply", "abs"}:
            return "integer" if all(k == "integer" for k in kinds) else "decimal"
        if fn in {"divide", "round"}:
            return "decimal"
        if fn == "coalesce":
            return kinds[0] if kinds else None
        if fn == "if" and len(kinds) == 3:
            yes, no = kinds[1], kinds[2]
            return "decimal" if {yes, no} == {"integer", "decimal"} else yes or no
        return "integer"  # year, month, day, length, *_between

    # --- Limpeza (o que deixou de ser usado sai) ------------------------------------------------

    def field_in_use(self, key: str) -> bool:
        dataset = self.dataset
        if any(s["key"] == key for s in dataset.get("sort", [])):
            return True
        if dataset.get("filter") and self._filters_calc(dataset["filter"], key):
            return True
        if key in dataset.get("group_by", []):
            return True
        if any(a.get("of") == key for a in dataset.get("aggregates", [])):
            return True

        def in_layout(value: Any) -> bool:
            if isinstance(value, list):
                return any(in_layout(item) for item in value)
            if not isinstance(value, dict):
                return False
            if value.get("dataset") == dataset["key"] and value.get("key") == key:
                return True
            if (
                value.get("type") == "data_table"
                and value.get("dataset") == dataset["key"]
                and any(c["key"] == key for c in value.get("columns", []))
            ):
                return True
            return any(in_layout(item) for item in value.values())

        return in_layout(self.doc["layout"])

    def _filters_calc(self, node: Doc, key: str) -> bool:
        if node["type"] == "group":
            return any(self._filters_calc(item, key) for item in node["items"])
        return bool(node.get("calc") == key)

    def drop_if_unused(self, key: str) -> None:
        if self.field_in_use(key):
            return
        dataset = self.dataset
        dataset["fields"] = [f for f in self.fields() if f["key"] != key]
        if "calculated" in dataset:
            dataset["calculated"] = [c for c in dataset["calculated"] if c["key"] != key]
            if not dataset["calculated"]:
                del dataset["calculated"]
        self.prune_joins()

    def prune_joins(self) -> None:
        dataset = self.dataset
        joins = dataset.get("joins", [])
        if not joins:
            return
        used: set[str] = set()

        def collect(value: Any) -> None:
            if isinstance(value, list):
                for item in value:
                    collect(item)
            elif isinstance(value, dict):
                if isinstance(value.get("table"), str) and isinstance(value.get("column"), str):
                    used.add(value["table"])
                for item in value.values():
                    collect(item)

        collect({k: v for k, v in dataset.items() if k != "joins"})
        while True:
            needed = used | {j.get("source", ROOT) for j in joins}
            kept = [j for j in joins if j["key"] in needed]
            if len(kept) == len(joins):
                break
            joins = kept
        dataset["joins"] = joins

    def refit_widths(self, table: Doc) -> None:
        explicit = [c["width_pct"] for c in table["columns"] if c.get("width_pct") is not None]
        if not explicit or not table["columns"]:
            return
        average = sum(explicit) / len(explicit)
        widths = fit_widths([c.get("width_pct") or average for c in table["columns"]])
        for column, width in zip(table["columns"], widths, strict=True):
            column["width_pct"] = width

    # --- Filtros ------------------------------------------------------------------------------

    def root_filter(self) -> Doc:
        current = self.dataset.get("filter")
        return copy.deepcopy(current) if current else {"type": "group", "op": "and", "items": []}

    def param_in_use(self, key: str) -> bool:
        def walk(value: Any) -> bool:
            if isinstance(value, list):
                return any(walk(item) for item in value)
            if not isinstance(value, dict):
                return False
            param = value.get("param")
            if param == key or (isinstance(param, list) and key in param):
                return True
            if value.get("type") == "parameter" and value.get("key") == key:
                return True
            return any(walk(item) for item in value.values())

        return walk(self.doc["data"]["datasets"]) or walk(self.doc["layout"])

    def commit_filter(self, root: Doc, dropped: Sequence[str] = ()) -> None:
        root["items"] = [i for i in root["items"] if i["type"] != "group" or i["items"]]
        while len(root["items"]) == 1 and root["items"][0]["type"] == "group":
            only = root["items"][0]
            root["op"], root["items"] = only.get("op", "and"), only["items"]
        if root["items"]:
            self.dataset["filter"] = root
        else:
            self.dataset.pop("filter", None)
        self.prune_joins()
        parameters = self.doc["data"].setdefault("parameters", [])
        self.doc["data"]["parameters"] = [
            p for p in parameters if p["key"] not in dropped or self.param_in_use(p["key"])
        ]

    def condition_text(self, node: Doc) -> str:
        if node["type"] == "group":
            joined = " e " if node.get("op", "and") == "and" else " ou "
            return "(" + joined.join(self.condition_text(item) for item in node["items"]) + ")"
        if node.get("calc"):
            calculated = self.calculated(node["calc"])
            name = (calculated or {}).get("label") or node["calc"]
        else:
            info = self.column_info(node["field"])
            name = info.label if info else node["field"]["column"]
        text = f"{name} {OPERATOR_LABELS.get(node['operator'], node['operator'])}"
        if node.get("param") is not None:
            return f"{text} (perguntado ao rodar)"
        value = node.get("value")
        if value is None:
            return text
        values = value if isinstance(value, list) else [value]
        shown = [_shown_value(v) for v in values]
        return f"{text} {' e '.join(shown) if node['operator'] == 'between' else ', '.join(shown)}"

    def make_parameter(self, label: str, logical_type: str, *, multiple: bool) -> str:
        parameters = self.doc["data"].setdefault("parameters", [])
        key = make_key(label, [p["key"] for p in parameters])
        parameters.append(
            {
                "key": key,
                "label": label[:LABEL_MAX],
                "type": logical_type,
                "required": False,
                "multiple": multiple,
            }
        )
        return key

    # --- Totais -------------------------------------------------------------------------------

    def used_in_texts(self, key: str) -> bool:
        dataset = self.dataset["key"]

        def walk(value: Any) -> bool:
            if isinstance(value, list):
                return any(walk(item) for item in value)
            if not isinstance(value, dict):
                return False
            if (
                value.get("type") == "aggregate"
                and value.get("dataset") == dataset
                and value.get("key") == key
            ):
                return True
            return any(walk(item) for item in value.values())

        return walk(self.doc["layout"])

    def ungroup_totals(self) -> None:
        dataset = self.dataset
        if dataset.get("group_by"):
            return
        with contextlib.suppress(OperationError):
            table = self.table()  # sem grupos, não há totais por grupo
            for name in ("summary", "group_filter", "group_order"):
                table.pop(name, None)
        dataset.pop("group_by", None)
        self.drop_charts(lambda _chart: True)
        for aggregate in dataset.get("aggregates", []):
            if aggregate.get("scope", "both") in {"group", "both"}:
                aggregate["scope"] = "report"
        try:
            table = self.table()
        except OperationError:
            return
        for key in table.pop("group_subtotals", []):
            totals = table.setdefault("totals", [])
            if key not in totals:
                totals.append(key)

    def drop_charts(self, which: Callable[[Doc], bool]) -> None:
        """Tira os gráficos do conjunto principal que `which` aponta (o total ou os grupos que
        eles usam saíram)."""
        key = self.dataset["key"]
        body = self.blocks("body")
        body[:] = [
            b
            for b in body
            if not (b.get("type") == "chart" and b.get("dataset") == key and which(b))
        ]

    def blocks(self, area: str) -> list[Doc]:
        blocks: list[Doc] = self.doc["layout"].setdefault(area, [])
        return blocks


def _one(target: KeyOrField) -> None:
    if (target.key is None) == (target.field is None):
        raise OperationError("Informe o campo pela chave (key) ou pelo catálogo (field), um só.")


RELATIVE_NAMES = {
    "today": "hoje",
    "month_start": "o início do mês",
    "month_end": "o fim do mês",
    "previous_month_start": "o início do mês anterior",
    "previous_month_end": "o fim do mês anterior",
    "year_start": "o início do ano",
    "year_end": "o fim do ano",
    "previous_year_start": "o início do ano passado",
    "previous_year_end": "o fim do ano passado",
}
_RELATIVE = re.compile(rf"^({'|'.join(RELATIVE_NAMES)})\s*(?:([+-])\s*(\d{{1,5}}))?$")


def relative_text(value: Doc) -> str:
    """“hoje − 90 dias”, “o início do ano passado”."""
    name = RELATIVE_NAMES.get(str(value.get("relative")), str(value.get("relative")))
    days = int(value.get("days") or 0)
    if not days:
        return name
    unit = "dia" if abs(days) == 1 else "dias"
    return f"{name} {'+' if days > 0 else '−'} {abs(days)} {unit}"


def _shown_value(value: Any) -> str:
    if isinstance(value, dict) and "relative" in value:
        return relative_text(value)
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    if isinstance(value, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", value):
        year, month, day = value.split("-")
        return f"{day}/{month}/{year}"
    return f"“{value}”" if isinstance(value, str) else str(value)


def _convert(raw: str, logical_type: str) -> Any:
    """Valor vindo da IA (texto) → valor do tipo do campo, ou `OperationError`."""
    text = raw.strip()
    try:
        if logical_type == "text":
            return raw
        if logical_type == "integer":
            return int(text)
        if logical_type == "decimal":
            return float(text.replace(",", ".")) if "," in text and "." not in text else float(text)
        if logical_type == "boolean":
            lowered = text.lower()
            if lowered in {"true", "sim", "yes", "1", "verdadeiro"}:
                return True
            if lowered in {"false", "não", "nao", "no", "0", "falso"}:
                return False
            raise ValueError
        if logical_type in {"date", "datetime"} and (found := _RELATIVE.match(text.lower())):
            # Data relativa (“today-90”, “previous_year_start”): calculada a cada execução.
            relative: Doc = {"relative": found[1]}
            if found[3]:
                relative["days"] = int(found[3]) * (-1 if found[2] == "-" else 1)
            return relative
        if logical_type == "date":
            if re.match(r"^\d{2}/\d{2}/\d{4}$", text):
                return datetime.strptime(text, "%d/%m/%Y").date().isoformat()
            return date.fromisoformat(text).isoformat()
        if logical_type == "datetime":
            if re.match(r"^\d{2}/\d{2}/\d{4}", text):
                pattern = "%d/%m/%Y %H:%M" if " " in text else "%d/%m/%Y"
                return datetime.strptime(text, pattern).isoformat(timespec="minutes")
            return datetime.fromisoformat(text).isoformat(timespec="minutes")
        if logical_type == "time":
            return time.fromisoformat(text).isoformat(timespec="minutes")
    except ValueError:
        pass
    expected = {
        "integer": "um número inteiro",
        "decimal": "um número",
        "boolean": "true ou false",
        "date": "uma data AAAA-MM-DD",
        "datetime": "uma data e hora AAAA-MM-DD HH:MM",
        "time": "uma hora HH:MM",
    }.get(logical_type)
    if expected is None:
        raise OperationError("Este campo não pode ser usado em filtros.")
    raise OperationError(f"O valor “{raw}” precisa ser {expected}.")


# --- As operações ------------------------------------------------------------------------------


def _set_base_table(editor: _Editor, op: SetBaseTable) -> str:
    table = editor.catalog.table(op.table)
    if table is None:
        raise OperationError(f"A tabela “{op.table}” não está no catálogo.")
    dataset = editor.dataset
    built = any(
        dataset.get(part)
        for part in ("fields", "calculated", "filter", "sort", "group_by", "aggregates")
    )
    if dataset.get("root") and built:
        raise OperationError(
            "O relatório já tem campos montados sobre a tabela base atual; "
            "a tabela base só pode ser escolhida num relatório vazio."
        )
    dataset["root"] = {"schema": table.schema, "table": table.name}
    dataset["joins"] = []
    return f"Usar {table.label} como tabela base"


def _add_column(editor: _Editor, op: AddColumn) -> str:
    table = editor.table(create=True)
    if len(table["columns"]) >= MAX_COLUMNS:
        raise OperationError(f"A tabela já tem o máximo de {MAX_COLUMNS} colunas.")
    titles = [editor.column_title(c) for c in table["columns"]]
    _, info, names = editor.resolve(op.field)
    key, _ = editor.ensure_field(op.field)
    existing = next((c for c in table["columns"] if c["key"] == key), None)
    if existing is not None:
        # Já está: nada a fazer (sem recusar a proposta inteira por isso).
        return f"A coluna {_quote(editor.column_title(existing))} já está na tabela"
    column: Doc = {"key": key}
    if op.title and op.title.strip():
        column["title"] = op.title.strip()[:LABEL_MAX]
    elif names and info.label in titles:
        column["title"] = f"{info.label} ({' › '.join(names)})"[:LABEL_MAX]
    position = (
        len(table["columns"])
        if op.position is None
        else min(op.position - 1, len(table["columns"]))
    )
    table["columns"].insert(position, column)
    editor.refit_widths(table)
    return f"Incluir a coluna {_quote(editor.column_title(column))}"


def _add_calculation(editor: _Editor, op: AddCalculation) -> str:
    """Campo calculado a partir da fórmula da IA (vira a expressão fechada do relatório)."""
    named: dict[str, Doc] = {}
    for item in op.fields:
        steps, info, link_names = editor.resolve(item.field)
        join = editor.ensure_joins(steps, link_names)
        named[item.name] = {"field": {"table": join, "column": info.name}}

    def by_label(name: str) -> str | None:
        """A chave do campo ou cálculo do relatório com esse nome na tela (sem acento/caixa)."""
        wanted = label_key(name)
        keys = [*(f["key"] for f in editor.fields()), *(c["key"] for c in editor.calculated_all())]
        return next((key for key in keys if label_key(editor.label(key)) == wanted), None)

    def field(name: str) -> Doc:
        if name in named:
            return copy.deepcopy(named[name])
        key = name if editor.field(name) or editor.calculated(name) else by_label(name)
        if key is not None and (existing := editor.field(key)) is not None:
            return {"field": copy.deepcopy(existing["ref"])}
        if key is not None and (calc := editor.calculated(key)) is not None:
            return copy.deepcopy(calc["expr"])  # um cálculo dentro de outro: a expressão dele
        known = [*named, *(f["key"] for f in editor.fields())]
        raise OperationError(
            f"“{name}” na fórmula não é um campo. Campos do catálogo entram em `fields` (com um "
            f"nome); do relatório, pela chave: {', '.join(known) or 'nenhum'}."
        )

    try:
        expr = parse_formula(op.formula, field)
    except FormulaError as exc:
        raise OperationError(f"Fórmula de {_quote(op.label)}: {exc}") from None
    label = " ".join(op.label.split())[:LABEL_MAX] or "Cálculo"
    taken = editor.output_keys()
    if op.key is not None:
        if op.key in taken or op.key == ROOT:
            raise OperationError(f"A chave “{op.key}” já existe no relatório; escolha outra.")
        key = op.key
    else:
        key = make_key(label, taken)
    calc: Doc = {"key": key, "label": label, "expr": expr}
    if op.format is not None:
        calc["format"] = op.format
    editor.dataset.setdefault("calculated", []).append(calc)

    def name(ref: Doc) -> str:
        info = editor.column_info(ref)
        return info.label if info else str(ref.get("column"))

    # A conta em português, para a pessoa ver como o resultado sai antes de aplicar.
    how = f" = {explain(expr, name)}"
    if not op.as_column:
        return f"Incluir o cálculo {_quote(label)} (chave “{key}”){how}"
    table = editor.table(create=True)
    if len(table["columns"]) >= MAX_COLUMNS:
        raise OperationError(f"A tabela já tem o máximo de {MAX_COLUMNS} colunas.")
    position = (
        len(table["columns"])
        if op.position is None
        else min(op.position - 1, len(table["columns"]))
    )
    table["columns"].insert(position, {"key": key})
    editor.refit_widths(table)
    return f"Incluir a coluna calculada {_quote(label)}{how}"


def _remove_column(editor: _Editor, op: RemoveColumn) -> str:
    table = editor.table()
    column = editor.column(op.key)
    title = editor.column_title(column)
    if len(table["columns"]) == 1:
        raise OperationError("A tabela precisa de pelo menos uma coluna.")
    table["columns"] = [c for c in table["columns"] if c["key"] != op.key]
    editor.refit_widths(table)
    editor.drop_if_unused(op.key)
    return f"Retirar a coluna {_quote(title)}"


def _move_column(editor: _Editor, op: MoveColumn) -> str:
    columns = editor.table()["columns"]
    column = editor.column(op.key)
    columns.remove(column)
    columns.insert(min(op.position - 1, len(columns)), column)
    return f"Mover a coluna {_quote(editor.column_title(column))} para a posição {op.position}"


def _rename_column(editor: _Editor, op: RenameColumn) -> str:
    column = editor.column(op.key)
    before = editor.column_title(column)
    title = " ".join(op.title.split())[:LABEL_MAX]
    if title:
        column["title"] = title
        return f"Renomear a coluna {_quote(before)} para {_quote(title)}"
    column.pop("title", None)
    return f"Voltar o título da coluna {_quote(before)} ao nome do campo"


def _set_column_format(editor: _Editor, op: SetColumnFormat) -> str:
    column = editor.column(op.key)
    if op.format:
        column["format"] = op.format
        title = _quote(editor.column_title(column))
        return f"Mostrar a coluna {title} como {FORMAT_LABELS[op.format]}"
    column.pop("format", None)
    return f"Voltar a coluna {_quote(editor.column_title(column))} ao formato padrão"


def _add_filter(editor: _Editor, op: AddFilter) -> str:
    root = editor.root_filter()
    _one(op.field)
    condition: Doc = {"type": "condition", "operator": op.operator}
    if op.field.field is not None:
        steps, info, names = editor.resolve(op.field.field)
        condition["field"] = {"table": editor.ensure_joins(steps, names), "column": info.name}
        kind, label = info.logical_type, info.label
    else:
        key = editor.key_of(op.field)
        item = editor.field(key)
        if item is None:
            # Um cálculo (idade, dias até o aniversário…): filtra pela mesma conta da coluna.
            calculated = editor.calculated(key) or {}
            condition["calc"] = key
            label = calculated.get("label") or key
            found_kind = editor.logical_type(key)
            if found_kind is None:
                raise OperationError(f"Não deu para saber o tipo do cálculo “{label}”.")
            kind = found_kind
        else:
            ref = dict(item["ref"])
            found = editor.column_info(ref)
            if found is None:
                raise OperationError(f"O campo “{key}” não está mais no catálogo.")
            condition["field"] = ref
            kind, label = found.logical_type, found.label
    allowed = OPERATORS_BY_TYPE.get(kind, set())
    if op.operator not in allowed:
        options = ", ".join(sorted(allowed, key=list(OPERATOR_LABELS).index)) or "nenhum"
        raise OperationError(
            f"O operador “{op.operator}” não vale para o campo “{label}” ({kind}). Use: {options}."
        )
    arity = 0 if op.operator in _EMPTY_OPERATORS else 2 if op.operator == "between" else None
    if op.ask and arity != 0:
        question = (op.question or label).strip()[:LABEL_MAX]
        if op.operator == "between":
            condition["param"] = [
                editor.make_parameter(f"{question} — de", kind, multiple=False),
                editor.make_parameter(f"{question} — até", kind, multiple=False),
            ]
        else:
            condition["param"] = editor.make_parameter(
                question, kind, multiple=op.operator == "in_list"
            )
    elif arity == 0:
        if op.values:
            raise OperationError(f"O operador “{op.operator}” não usa valores.")
    else:
        values = [_convert(value, kind) for value in op.values]
        if op.operator == "between" and len(values) != 2:
            raise OperationError("“between” precisa de dois valores: de e até.")
        if op.operator == "in_list" and not values:
            raise OperationError("“in_list” precisa de pelo menos um valor.")
        if op.operator not in {"between", "in_list"} and len(values) != 1:
            raise OperationError(f"O operador “{op.operator}” usa um valor só.")
        condition["value"] = values if op.operator in {"between", "in_list"} else values[0]
    root["items"].append(condition)
    editor.commit_filter(root)
    return f"Filtrar: {editor.condition_text(condition)}"


def _remove_filter(editor: _Editor, op: RemoveFilter) -> str:
    root = editor.root_filter()
    if not 1 <= op.number <= len(root["items"]):
        raise OperationError(f"Não há filtro {op.number}; o relatório tem {len(root['items'])}.")
    removed = root["items"].pop(op.number - 1)
    text = editor.condition_text(removed)

    def params(node: Doc) -> list[str]:
        if node["type"] == "group":
            return [key for item in node["items"] for key in params(item)]
        param = node.get("param")
        return param if isinstance(param, list) else [param] if param else []

    editor.commit_filter(root, params(removed))
    return f"Retirar o filtro {text}"


def _set_filter_logic(editor: _Editor, op: SetFilterLogic) -> str:
    root = editor.root_filter()
    if not root["items"]:
        raise OperationError("O relatório não tem filtros.")
    root["op"] = op.logic
    editor.commit_filter(root)
    return "Filtros: todos precisam valer" if op.logic == "and" else "Filtros: basta um valer"


_DIRECTIONS = {
    "text": ("A → Z", "Z → A"),
    "integer": ("menor → maior", "maior → menor"),
    "decimal": ("menor → maior", "maior → menor"),
    "date": ("mais antiga → mais recente", "mais recente → mais antiga"),
    "datetime": ("mais antiga → mais recente", "mais recente → mais antiga"),
    "time": ("mais cedo → mais tarde", "mais tarde → mais cedo"),
    "boolean": ("Não → Sim", "Sim → Não"),
}


def _set_sort(editor: _Editor, op: SetSort) -> str:
    dataset = editor.dataset
    before = [s["key"] for s in dataset.get("sort", [])]
    items: list[Doc] = []
    for wanted in op.items:
        key = editor.key_of(wanted.field)
        if any(s["key"] == key for s in items):
            raise OperationError(f"O campo “{editor.label(key)}” aparece duas vezes na ordem.")
        items.append({"key": key, "dir": wanted.direction})
    if items:
        dataset["sort"] = items
    else:
        dataset.pop("sort", None)
    for key in before:
        editor.drop_if_unused(key)
    if not items:
        return "Tirar a ordenação"
    shown = []
    for item in items:
        asc, desc = _DIRECTIONS.get(
            editor.logical_type(item["key"]) or "", ("crescente", "decrescente")
        )
        shown.append(f"{editor.label(item['key'])} ({asc if item['dir'] == 'asc' else desc})")
    return f"Ordenar por {_words(shown)}"


def _set_grouping(editor: _Editor, op: SetGrouping) -> str:
    dataset = editor.dataset
    before = list(dataset.get("group_by", []))
    keys: list[str] = []
    for target in op.fields:
        key = editor.key_of(target)
        if key in keys:
            raise OperationError(
                f"O campo “{editor.label(key)}” aparece duas vezes no agrupamento."
            )
        keys.append(key)
    if keys:
        dataset["group_by"] = keys
    else:
        dataset.pop("group_by", None)
        editor.ungroup_totals()
    for key in before:
        editor.drop_if_unused(key)
    if not keys:
        return "Tirar o agrupamento"
    return f"Agrupar por {_words([editor.label(key) for key in keys])}"


def _add_total(editor: _Editor, op: AddTotal) -> str:
    table = editor.table()
    dataset = editor.dataset
    shown = set(table.get("totals", [])) | set(table.get("group_subtotals", []))
    if len(shown) >= MAX_TOTALS:
        raise OperationError(f"A tabela já tem o máximo de {MAX_TOTALS} totais.")
    if op.where != "report" and not dataset.get("group_by"):
        raise OperationError("Para totais por grupo, agrupe antes (set_grouping).")
    of: str | None = None
    if op.function != "count":
        if op.of is None:
            raise OperationError(f"O total “{op.function}” precisa do campo (of).")
        of = editor.key_of(op.of)
        kind = editor.logical_type(of)
        if op.function in {"sum", "avg"} and kind not in {None, "integer", "decimal"}:
            raise OperationError(
                f"Só dá para somar ou tirar a média de números; “{editor.label(of)}” não é."
            )
    label = (op.label or "").strip() or (
        "Quantidade"
        if op.function == "count"
        else f"{FN_NAMES[op.function]} {editor.label(of or '')}"
    )
    label = label[:LABEL_MAX]
    key = make_key(label or "total", editor.output_keys())
    aggregate: Doc = {"key": key, "fn": op.function, "scope": op.where, "label": label}
    if of is not None:
        aggregate["of"] = of
    dataset.setdefault("aggregates", []).append(aggregate)
    if op.where != "group":
        table.setdefault("totals", []).append(key)
    if op.where != "report":
        table.setdefault("group_subtotals", []).append(key)
    return f"Incluir o total {_quote(label)} {WHERE_NAMES[op.where]}"


def _remove_total(editor: _Editor, op: RemoveTotal) -> str:
    table = editor.table()
    shown = list(dict.fromkeys([*table.get("totals", []), *table.get("group_subtotals", [])]))
    if op.key not in shown:
        raise OperationError(
            f"“{op.key}” não é total da tabela. Totais: {', '.join(shown) or 'nenhum'}."
        )
    label = editor.label(op.key)
    for place in ("totals", "group_subtotals"):
        if place in table:
            table[place] = [k for k in table[place] if k != op.key]
            if not table[place]:
                del table[place]
    # O que dependia desse total sai junto: percentuais, condições e ordem dos grupos.
    for place in ("shares", "group_filter"):
        kept = [
            item
            for item in table.get(place, [])
            if op.key not in (item.get("total"), item.get("key"))
        ]
        if kept:
            table[place] = kept
        else:
            table.pop(place, None)
    if (table.get("group_order") or {}).get("key") == op.key:
        table.pop("group_order", None)
    editor.drop_charts(lambda chart: chart.get("value") == op.key)
    if not editor.used_in_texts(op.key):
        dataset = editor.dataset
        removed = editor.aggregate(op.key)
        dataset["aggregates"] = [a for a in dataset.get("aggregates", []) if a["key"] != op.key]
        if not dataset["aggregates"]:
            del dataset["aggregates"]
        if removed and removed.get("of"):
            editor.drop_if_unused(removed["of"])
    return f"Retirar o total {_quote(label)}"


def _set_page(editor: _Editor, op: SetPage) -> str:
    page = editor.doc.setdefault("page", {})
    parts: list[str] = []
    if op.orientation is not None:
        page["orientation"] = op.orientation
        parts.append(
            "folha deitada (paisagem)" if op.orientation == "landscape" else "folha em pé (retrato)"
        )
    if op.margins_mm is not None:
        if any(margin < 0 or margin > 50 for margin in op.margins_mm):
            raise OperationError("As margens vão de 0 a 50 mm.")
        page["margins_mm"] = list(op.margins_mm)
        shown = [f"{m:g}".replace(".", ",") for m in op.margins_mm]
        parts.append(f"margens de {_words(shown)} mm")
    if op.font_size is not None:
        page["font_size"] = op.font_size
        parts.append(f"letra tamanho {op.font_size}")
    if not parts:
        raise OperationError("Informe a orientação, as margens ou o tamanho da letra.")
    text = _words(parts)
    return text[0].upper() + text[1:]


def _set_table_style(editor: _Editor, op: SetTableStyle) -> str:
    table = editor.table()
    style = table.setdefault("style", {})
    parts: list[str] = []
    if op.lines is not None:
        style["lines"] = op.lines
        parts.append(
            {"rows": "linhas entre os registros", "grid": "grade", "none": "sem linhas"}[op.lines]
        )
    if op.striped is not None:
        style["striped"] = op.striped
        parts.append("linhas alternadas" if op.striped else "sem linhas alternadas")
    if op.compact is not None:
        style["compact"] = op.compact
        parts.append("compacta" if op.compact else "tamanho normal")
    if op.empty_message is not None:
        message = " ".join(op.empty_message.split())[:LABEL_MAX]
        if message:
            table["empty_message"] = message
            parts.append(f"sem registros, mostrar {_quote(message)}")
        else:
            table.pop("empty_message", None)
            parts.append("sem registros, a mensagem padrão")
    if not parts:
        raise OperationError("Informe o que mudar na aparência da tabela.")
    return f"Tabela: {_words(parts)}"


def _set_summary(editor: _Editor, op: SetSummary) -> str:
    table = editor.table()
    if not op.on:
        for name in ("summary", "group_filter", "group_order"):
            table.pop(name, None)
        return "Tabela: volta a listar os registros"
    if not editor.dataset.get("group_by"):
        raise OperationError(
            "Para mostrar só os totais, agrupe antes (set_grouping, ex.: por departamento)."
        )
    added = ""
    if not table.get("group_subtotals"):
        added = _add_total(editor, AddTotal(function="count", where="group"))
    table["summary"] = True
    summary = "Tabela: só os totais de cada grupo, uma linha por grupo"
    return f"{added}; {summary[0].lower()}{summary[1:]}" if added else summary


def _set_top(editor: _Editor, op: SetTop) -> str:
    table = editor.table()
    if op.n is None:
        table.pop("top", None)
        return "Tabela: mostrar todos"
    table["top"] = op.n
    what = "grupos" if table.get("summary") else "registros"
    return f"Tabela: só os {op.n} primeiros {what}, pela ordem"


def _group_total(
    editor: _Editor, function: str, of: KeyOrField | None, *, summarize: bool = True
) -> tuple[str, list[str]]:
    """O total por grupo (`function` de `of`) — o que já existe ou um novo — e o que mudou. Liga
    a tabela de totais por grupo (com `summarize`; sempre, se a tabela não tem colunas)."""
    table = editor.table()
    done: list[str] = []
    if not editor.dataset.get("group_by"):
        raise OperationError("Agrupe antes (set_grouping, ex.: por cargo).")
    of_key = editor.key_of(of) if of is not None and function != "count" else None
    for aggregate in editor.dataset.get("aggregates", []):
        if (
            aggregate["fn"] == function
            and aggregate.get("of") == of_key
            and aggregate["key"] in table.get("group_subtotals", [])
        ):
            key = str(aggregate["key"])
            break
    else:
        done.append(_add_total(editor, AddTotal(function=function, of=of, where="group")))
        key = str(editor.dataset["aggregates"][-1]["key"])
    if not table.get("summary") and (summarize or not table.get("columns")):
        table["summary"] = True
        done.append("Tabela: só os totais de cada grupo, uma linha por grupo")
    return key, done


KIND_NAMES = {
    "bar": "barras",
    "column": "colunas",
    "pie": "pizza",
    "line": "linha",
}


def _add_chart(editor: _Editor, op: AddChart) -> str:
    if not editor.dataset.get("group_by"):
        raise OperationError(
            "O gráfico mostra os totais de cada grupo: agrupe antes (set_grouping, ex.: por "
            "departamento)."
        )
    if op.function != "count" and op.of is None:
        raise OperationError(f"O total “{op.function}” precisa do campo (of).")
    key, done = _group_total(editor, op.function, op.of, summarize=False)
    chart: Doc = {
        "type": "chart",
        "dataset": editor.dataset["key"],
        "kind": op.kind,
        "value": key,
        "order": op.order,
        "show_values": op.show_values,
    }
    if op.title and op.title.strip():
        chart["title"] = op.title.strip()[:LABEL_MAX]
    if op.top is not None:
        chart["top"] = op.top
    body = editor.blocks("body")
    table = editor.table()
    index = next(i for i, block in enumerate(body) if block is table)
    body.insert(index + (1 if op.placement == "after_table" else 0), chart)
    group = editor.label(editor.dataset["group_by"][0])
    summary = (
        f"Incluir um gráfico de {KIND_NAMES[op.kind]}: {_quote(editor.label(key))} por "
        f"{_quote(group)}"
    )
    return "; ".join([*done, summary])


def _add_group_filter(editor: _Editor, op: AddGroupFilter) -> str:
    key, done = _group_total(editor, op.function, op.of)
    kind = editor.logical_type(key) or "decimal"
    if op.function in {"count", "count_distinct"}:
        kind = "integer"
    elif op.function == "avg":
        kind = "decimal"
    values = [_convert(value, kind) for value in op.values]
    if (op.operator == "between") != (len(values) == 2):
        raise OperationError("“between” usa dois valores (de, até); as outras comparações, um.")
    condition: Doc = {
        "key": key,
        "operator": op.operator,
        "value": values if op.operator == "between" else values[0],
    }
    editor.table().setdefault("group_filter", []).append(condition)
    label = editor.label(key)
    shown = " e ".join(_number_text(v) for v in values)
    operator = OPERATOR_LABELS.get(op.operator, op.operator)
    return "; ".join([*done, f"Só os grupos com {label} {operator} {shown}"])


def _add_share(editor: _Editor, op: AddShare) -> str:
    table = editor.table()
    dataset = editor.dataset
    summary = bool(table.get("summary"))
    grouped = bool(dataset.get("group_by"))
    if op.function == "count" and not summary:
        raise OperationError(
            "Percentual de quantidade só na tabela de totais por grupo (cada grupo no total)."
        )
    if op.within == "group" and (summary or not grouped):
        raise OperationError(
            "Percentual do grupo precisa de agrupamento e da lista de registros; na tabela de "
            "totais, o percentual é sobre o total geral (within report)."
        )
    if op.function == "sum" and op.of is None:
        raise OperationError("Informe o campo somado (of).")
    of_key = editor.key_of(op.of) if op.function == "sum" and op.of is not None else None
    places = {"group": {"group", "both"}, "report": {"report", "both"}}[op.within]
    done: list[str] = []
    for aggregate in dataset.get("aggregates", []):
        usable = aggregate["fn"] == op.function and aggregate.get("of") == of_key
        scope_ok = aggregate.get("scope", "both") in places
        shown = not summary or aggregate["key"] in table.get("group_subtotals", [])
        if usable and shown and summary and not scope_ok:
            # Total só por grupo: passa a valer também no relatório (o todo do percentual).
            aggregate["scope"] = "both"
            scope_ok = True
        if usable and scope_ok and shown:
            total = str(aggregate["key"])
            break
    else:
        where = "both" if grouped else "report"
        done.append(_add_total(editor, AddTotal(function=op.function, of=op.of, where=where)))
        total = str(dataset["aggregates"][-1]["key"])
    base = editor.label(of_key) if of_key else "Quantidade"
    label = (op.label or "").strip() or (
        f"% {base} no grupo" if op.within == "group" else f"% {base}"
    )
    keys = [*editor.output_keys(), *(s["key"] for s in table.get("shares", []))]
    key = make_key(label, keys)
    share: Doc = {"key": key, "label": label[:LABEL_MAX], "total": total, "within": op.within}
    table.setdefault("shares", []).append(share)
    where_text = "do grupo" if op.within == "group" else "do total geral"
    return "; ".join([*done, f"Incluir a coluna {_quote(label)}: parte {where_text}, em %"])


def _set_page_per_group(editor: _Editor, op: SetPagePerGroup) -> str:
    table = editor.table()
    if not op.on:
        table.pop("page_per_group", None)
        return "Tabela: grupos seguidos, sem quebrar a página"
    if not editor.dataset.get("group_by"):
        raise OperationError("Para uma página por grupo, agrupe antes (set_grouping).")
    if table.get("summary"):
        raise OperationError(
            "Na tabela de totais (uma linha por grupo) não há uma página por grupo."
        )
    table["page_per_group"] = True
    first = editor.label(editor.dataset["group_by"][0])
    return f"Tabela: uma página para cada {first}"


def _set_pivot(editor: _Editor, op: SetPivot) -> str:
    table = editor.table()
    if not op.on:
        for name in ("pivot", "pivot_value", "pivot_change"):
            table.pop(name, None)
        return "Tabela: sem a matriz (volta aos totais de cada grupo)"
    if op.columns is None:
        raise OperationError("Diga o campo que vira as colunas da matriz (columns).")
    dataset = editor.dataset
    rows = [key for key in dataset.get("group_by", [])]
    across = editor.key_of(op.columns)
    rows = [key for key in rows if key != across]
    if not rows:
        raise OperationError(
            "A matriz precisa do que vai nas linhas: agrupe antes (set_grouping, ex.: por "
            "departamento) e depois diga o campo das colunas."
        )
    if len(rows) >= 5:
        raise OperationError("A matriz aceita até 4 agrupamentos nas linhas.")
    dataset["group_by"] = [*rows, across]
    done: list[str] = []
    if not table.get("group_subtotals"):
        done.append(_add_total(editor, AddTotal(function="count", where="group")))
    value = op.value or table["group_subtotals"][0]
    if value not in table["group_subtotals"]:
        keys = ", ".join(table["group_subtotals"])
        raise OperationError(f"“{value}” não é um total por grupo da tabela. Totais: {keys}.")
    for name in ("shares", "page_per_group"):
        table.pop(name, None)
    table["summary"] = True
    table["pivot"] = True
    table["pivot_value"] = value
    if op.change:
        table["pivot_change"] = True
    else:
        table.pop("pivot_change", None)
    aggregate = editor.aggregate(value)
    what = str(aggregate.get("label") or value) if aggregate else value
    text = (
        f"Tabela: matriz com {_words([editor.label(key) for key in rows])} nas linhas, "
        f"{editor.label(across)} nas colunas e {_quote(what)} em cada cruzamento"
    )
    if op.change:
        text += ", com a variação em % de uma coluna para a anterior"
    return "; ".join([*done, text])


def _add_summary_table(editor: _Editor, op: AddSummaryTable) -> str:
    table = editor.table()
    dataset = editor.dataset
    if not dataset.get("group_by"):
        raise OperationError("Para a aba de resumo, agrupe antes (set_grouping).")
    if table.get("summary"):
        raise OperationError("A tabela já mostra só os totais de cada grupo.")
    body: list[Doc] = editor.doc["layout"]["body"]
    if any(
        block.get("type") == "data_table"
        and block.get("dataset") == dataset["key"]
        and block.get("summary")
        for block in body
    ):
        raise OperationError("O relatório já tem a tabela de resumo.")
    done: list[str] = []
    if not table.get("group_subtotals"):
        done.append(_add_total(editor, AddTotal(function="count", where="group")))
    title = op.title or "Resumo"
    summary: Doc = {
        "type": "data_table",
        "dataset": dataset["key"],
        "columns": [],
        "summary": True,
        "group_subtotals": list(table["group_subtotals"]),
    }
    if table.get("totals"):
        summary["totals"] = list(table["totals"])
    place = body.index(table) + 1
    heading: Doc = {"type": "heading", "level": 2, "content": [{"type": "text", "text": title}]}
    body[place:place] = [heading, summary]
    return "; ".join([*done, f"Aba {_quote(title)}: só os totais de cada grupo, depois da lista"])


def _set_data_bars(editor: _Editor, op: SetDataBars) -> str:
    table = editor.table()
    if not op.columns:
        table.pop("bars", None)
        return "Tabela: sem barras de dados"
    shares = [share["key"] for share in table.get("shares", [])]
    keys: list[str] = []
    for target in op.columns:
        if target.key is not None and target.key in shares:
            key = target.key
        else:
            key = editor.key_of(target, aggregates=True)
        shown = {column["key"] for column in table.get("columns", [])} | set(shares)
        if table.get("summary"):
            shown |= set(table.get("group_subtotals", []))
        if key not in shown:
            raise OperationError(
                f"“{editor.label(key)}” não é coluna da tabela: inclua a coluna antes."
            )
        numeric = editor.logical_type(key) in {None, "integer", "decimal"}
        if key not in shares and editor.aggregate(key) is None and not numeric:
            raise OperationError(f"Barras só para números; “{editor.label(key)}” não é.")
        if key not in keys:
            keys.append(key)
    table["bars"] = keys
    return f"Tabela: barras de dados em {_words([_quote(editor.label(key)) for key in keys])}"


TONE_NAMES = {"red": "vermelho", "green": "verde", "amber": "laranja", "blue": "azul"}


def _add_highlight(editor: _Editor, op: AddHighlight) -> str:
    table = editor.table()
    key = editor.key_of(op.column)
    column = next((c for c in table["columns"] if c["key"] == key), None)
    if column is None:
        if op.column.field is None:
            raise OperationError(f"“{key}” não é coluna da tabela.")
        column = {"key": key}
        table["columns"].append(column)
        editor.refit_widths(table)
    kind = editor.logical_type(key) or "text"
    rule: Doc = {"operator": op.operator, "tone": op.color}
    if op.operator != "is_empty":
        if not op.values:
            raise OperationError("Informe o valor da regra (values).")
        values = [raw if op.operator == "contains" else _convert(raw, kind) for raw in op.values]
        if (op.operator == "between") != (len(values) == 2):
            raise OperationError("“between” usa dois valores (de, até); as outras, um.")
        rule["value"] = values if op.operator == "between" else values[0]
    column.setdefault("highlights", []).append(rule)
    shown = (
        " e ".join(_number_text(v) for v in rule.get("value", []) if True)
        if isinstance(rule.get("value"), list)
        else _number_text(rule["value"])
        if "value" in rule
        else ""
    )
    operator = OPERATOR_LABELS.get(op.operator, op.operator)
    title = editor.column_title(column)
    return f"Destacar em {TONE_NAMES[op.color]}: {title} {operator} {shown}".rstrip()


def _make_records(editor: _Editor, op: MakeRecords) -> str:
    """A tabela vira fichas (uma por registro): título em destaque e “Campo: valor”."""
    body: list[Doc] = editor.doc["layout"]["body"]
    dataset = editor.dataset["key"]
    title_key = editor.key_of(op.title) if op.title is not None else None
    keys = [editor.key_of(item) for item in op.fields]
    content: list[Doc] = []
    if title_key:
        content.append(
            {"type": "heading", "level": 2, "content": [_field_inline(dataset, title_key)]}
        )
    for key in keys:
        if key == title_key:
            continue
        content.append(
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": f"{editor.label(key)}: ", "marks": ["bold"]},
                    _field_inline(dataset, key),
                ],
            }
        )
    records: Doc = {
        "type": "record_section",
        "dataset": dataset,
        "content": content,
        "page_break_between": op.page_break_between,
    }
    position = next((i for i, b in enumerate(body) if b.get("type") == "data_table"), len(body))
    replaced = position < len(body)
    if replaced:
        old = body.pop(position)
        body.insert(position, records)
        for column in old.get("columns", []):
            editor.drop_if_unused(column["key"])
    else:
        body.append(records)
    each = "uma por página" if op.page_break_between else "uma depois da outra"
    names = ", ".join(editor.label(k) for k in keys)
    what = "Trocar a tabela por fichas" if replaced else "Incluir fichas"
    return f"{what} ({each}): {names}"


def _field_inline(dataset: str, key: str) -> Doc:
    return {"type": "field", "dataset": dataset, "key": key}


def _number_text(value: Any) -> str:
    """5000.0 → “5.000”; 1234.5 → “1.234,5”."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return _shown_value(value)
    whole = float(value).is_integer()
    text = f"{int(value):,}" if whole else f"{value:,.2f}".rstrip("0")
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


def _set_group_order(editor: _Editor, op: SetGroupOrder) -> str:
    key, done = _group_total(editor, op.function, op.of)
    editor.table()["group_order"] = {"key": key, "dir": op.direction}
    way = "do maior para o menor" if op.direction == "desc" else "do menor para o maior"
    return "; ".join([*done, f"Grupos em ordem de {editor.label(key)}, {way}"])


def _text_block(kind: str, text: str, *, level: int = 2, align: str = "left") -> Doc:
    block: Doc = {"type": kind, "content": [{"type": "text", "text": text}], "align": align}
    if kind == "heading":
        block["level"] = level
    return block


def _set_title(editor: _Editor, op: SetTitle) -> str:
    body = editor.blocks("body")
    first = body[0] if body else None
    if first is not None and first.get("type") == "heading" and first.get("level", 1) == 1:
        first["content"] = [{"type": "text", "text": op.text}]
    else:
        body.insert(0, _text_block("heading", op.text, level=1))
    return f"Título do relatório: {_quote(op.text)}"


def _add_text(editor: _Editor, op: AddText) -> str:
    blocks = editor.blocks(op.area)
    position = len(blocks)
    if op.placement == "start":
        position = 0
    elif op.placement in {"before_table", "after_table"}:
        if op.area == "body":
            table = editor.table()
            index = next(i for i, block in enumerate(blocks) if block is table)
            position = index if op.placement == "before_table" else index + 1
        elif op.placement == "before_table":
            position = 0
    blocks.insert(position, _text_block(op.kind, op.text, level=op.level, align=op.align))
    noun = "o título" if op.kind == "heading" else "o texto"
    return f"Incluir {noun} {_quote(op.text)} no {AREA_NAMES[op.area]}"


def _block_at(editor: _Editor, area: str, number: int) -> Doc:
    blocks = editor.blocks(area)
    if not 1 <= number <= len(blocks):
        raise OperationError(f"Não há bloco {number} no {AREA_NAMES[area]}; há {len(blocks)}.")
    return blocks[number - 1]


def _block_text(block: Doc) -> str:
    if block.get("type") == "chart":
        return str(block.get("title") or "")
    texts = [i.get("text", "") for i in block.get("content", []) if i.get("type") == "text"]
    return " ".join(texts).strip()


def _update_text(editor: _Editor, op: UpdateText) -> str:
    block = _block_at(editor, op.area, op.number)
    if block.get("type") not in {"heading", "paragraph"}:
        raise OperationError(
            f"O bloco {op.number} do {AREA_NAMES[op.area]} é "
            f"{BLOCK_NAMES.get(block.get('type', ''), 'outro')}, não um título ou texto."
        )
    block["content"] = [{"type": "text", "text": op.text}]
    noun = "o título" if block["type"] == "heading" else "o texto"
    return f"Trocar {noun} do {AREA_NAMES[op.area]} por {_quote(op.text)}"


def _remove_block(editor: _Editor, op: RemoveBlock) -> str:
    block = _block_at(editor, op.area, op.number)
    if op.area == "body" and block.get("type") == "data_table":
        try:
            main = editor.table()
        except OperationError:
            main = None
        if block is main:
            raise OperationError("A tabela principal do relatório não pode ser retirada.")
    blocks = editor.blocks(op.area)
    if op.area == "body" and len(blocks) == 1:
        raise OperationError("O corpo do relatório precisa de pelo menos um bloco.")
    blocks.remove(block)
    name = BLOCK_NAMES.get(block.get("type", ""), "bloco")
    text = _block_text(block)
    return (
        f"Retirar {'a' if name in _FEMININE else 'o'} {name}"
        + (f" {_quote(text)}" if text else "")
        + f" do {AREA_NAMES[op.area]}"
    )


def _add_page_number(editor: _Editor, op: AddPageNumber) -> str:
    footer = editor.blocks("footer")
    existing = next((b for b in footer if b.get("type") == "page_number"), None)
    if existing is not None:
        existing["align"] = op.align
    else:
        footer.append({"type": "page_number", "align": op.align})
    return "Mostrar o número da página no rodapé"


OPACITY_NAMES = ((8, "bem clarinha"), (18, "clara"), (30, "média"), (60, "forte"))
ALIGN_NAMES = {"left": "à esquerda", "center": "no centro", "right": "à direita"}


def _opacity(percent: int) -> str:
    return next(name for limit, name in OPACITY_NAMES if percent <= limit)


def _whose(editor: _Editor, logo: Logo) -> str:
    """“a logo da empresa” ou, com várias empresas, “a logo da Aurora”."""
    return f"a logo da {logo.label}" if len(editor.logos.items) > 1 else "a logo da empresa"


def _set_watermark(editor: _Editor, op: SetWatermark) -> str:
    logo = editor.company_logo(op.company)
    page = editor.doc.setdefault("page", {})
    page["watermark"] = {
        "image_id": logo.image_id,
        "opacity_pct": op.opacity_pct,
        "width_pct": op.width_pct,
    }
    return (
        f"Marca d’água com {_whose(editor, logo)} no centro das páginas, "
        f"{_opacity(op.opacity_pct)} ({op.opacity_pct}%), ocupando {op.width_pct}% da largura"
    )


def _remove_watermark(editor: _Editor, _op: RemoveWatermark) -> str:
    page = editor.doc.get("page", {})
    if not page.get("watermark"):
        raise OperationError("O relatório não tem marca d’água.")
    del page["watermark"]
    return "Retirar a marca d’água"


def _add_logo(editor: _Editor, op: AddLogo) -> str:
    logo = editor.company_logo(op.company)
    blocks = editor.blocks(op.area)
    block = {"type": "image", "image_id": logo.image_id, "width_pct": op.width_pct}
    block |= {"align": op.align, "alt": f"Logo da {logo.label}" if logo.key else "Logo da empresa"}
    blocks.insert(0 if op.placement == "start" else len(blocks), block)
    return f"Incluir {_whose(editor, logo)} no {AREA_NAMES[op.area]}, {ALIGN_NAMES[op.align]}"


# --- Resposta com um número -----------------------------------------------------------------------

# Junto do answer_number, só o que monta as condições da conta.
NUMBER_COMPANIONS = (AddFilter, SetFilterLogic, AddCalculation)


def _answer_number(_editor: _Editor, _op: AnswerNumber) -> str:
    raise OperationError(
        "answer_number não muda o relatório: vai sozinho (com os filtros e cálculos da conta), "
        "sem outras mudanças."
    )


def _name_column(table: TableInfo) -> str | None:
    """O campo que identifica cada registro na lista da conta: o nome, se houver."""
    columns = list(table.columns.values())
    named = next((c for c in columns if label_key(c.label).startswith("nome")), None)
    text = next((c for c in columns if c.logical_type == "text" and not c.primary_key), None)
    found = named or text or (columns[0] if columns else None)
    return found.name if found else None


def _number_how(op: AnswerNumber, table: TableInfo, editor: _Editor, of: str | None) -> str:
    if op.function == "count":
        return f"Conta: quantidade de registros de {table.label}"
    shown = editor.label(of or "")
    if op.function == "count_distinct":
        return f"Conta: quantidade de valores diferentes de {shown} em {table.label}"
    return f"Conta: {FN_NAMES[op.function].lower()} {shown} em {table.label}"


def number_document(
    definition: Doc, operations: Sequence[Operation], catalog: CatalogView
) -> tuple[Doc, AnswerNumber, list[str]]:
    """A conta de uma resposta com número: um relatório à parte (no mesmo banco), sobre a tabela
    pedida, com as condições, a lista de quem entra na conta e o total geral — o número. O
    relatório aberto não muda. Devolve (documento, o pedido, como a conta foi feita)."""
    asks = [op for op in operations if isinstance(op, AnswerNumber)]
    if len(asks) != 1:
        raise OperationError("Uma resposta com número tem um answer_number só.")
    ask = asks[0]
    for index, operation in enumerate(operations):
        if not isinstance(operation, (AnswerNumber, *NUMBER_COMPANIONS)):
            raise OperationError(
                f"Com answer_number, use só add_filter, add_calculation e set_filter_logic (as "
                f"condições da conta): “{operation.op}” mudaria o relatório, e numa resposta com "
                "número o relatório não muda.",
                index=index,
            )
        if isinstance(operation, AddFilter) and operation.ask:
            raise OperationError(
                "Numa resposta com número não dá para perguntar valores (ask): use o valor pedido.",
                index=index,
            )
    table = catalog.table(ask.table)
    if table is None:
        raise OperationError(f"A tabela “{ask.table}” não está no catálogo.")
    source = definition["data"]["datasets"][0]["source_id"]
    doc: Doc = {
        "schema_version": 1,
        "page": copy.deepcopy(definition.get("page"))
        or {"size": "A4", "orientation": "portrait", "margins_mm": [20, 15, 20, 15]},
        "data": {
            "datasets": [
                {"key": "dados", "source_id": source, "root": None, "joins": [], "fields": []}
            ],
            "parameters": [],
        },
        "layout": {
            "header": [],
            "body": [
                _text_block("heading", ask.label, level=1),
                {"type": "data_table", "dataset": "dados", "columns": []},
            ],
            "footer": [],
        },
    }
    editor = _Editor(doc, catalog)
    _set_base_table(editor, SetBaseTable(table=ask.table))
    how: list[str] = []
    for index, operation in enumerate(operations):
        if isinstance(operation, AnswerNumber):
            continue
        try:
            how.append(_APPLY[type(operation)](editor, operation))
        except OperationError as exc:
            exc.index = index
            raise
    index = operations.index(ask)
    try:
        name = _name_column(table)
        columns = list(ask.columns) or ([FieldPath(column=name)] if name else [])
        if ask.of is not None and ask.of not in columns:
            columns.append(ask.of)
        for path in columns:
            _add_column(editor, AddColumn(field=path))
        if ask.function != "count" and ask.of is None:
            raise OperationError(f"A conta “{ask.function}” precisa do campo (of).")
        of = KeyOrField(field=ask.of) if ask.of is not None else None
        _add_total(editor, AddTotal(function=ask.function, of=of, where="report", label=ask.label))
        aggregate = editor.dataset["aggregates"][-1]
        how.insert(0, _number_how(ask, table, editor, aggregate.get("of")))
    except OperationError as exc:
        exc.index = index
        raise
    return editor.doc, ask, how


_APPLY: dict[type[Any], Callable[[_Editor, Any], str]] = {
    SetBaseTable: _set_base_table,
    AddColumn: _add_column,
    AddCalculation: _add_calculation,
    RemoveColumn: _remove_column,
    MoveColumn: _move_column,
    RenameColumn: _rename_column,
    SetColumnFormat: _set_column_format,
    AddFilter: _add_filter,
    RemoveFilter: _remove_filter,
    SetFilterLogic: _set_filter_logic,
    SetSort: _set_sort,
    SetGrouping: _set_grouping,
    AddTotal: _add_total,
    RemoveTotal: _remove_total,
    SetPage: _set_page,
    SetTableStyle: _set_table_style,
    SetSummary: _set_summary,
    SetTop: _set_top,
    AddGroupFilter: _add_group_filter,
    SetGroupOrder: _set_group_order,
    AddShare: _add_share,
    SetPagePerGroup: _set_page_per_group,
    SetPivot: _set_pivot,
    AddSummaryTable: _add_summary_table,
    SetDataBars: _set_data_bars,
    AddHighlight: _add_highlight,
    MakeRecords: _make_records,
    AddChart: _add_chart,
    AnswerNumber: _answer_number,
    SetTitle: _set_title,
    AddText: _add_text,
    UpdateText: _update_text,
    RemoveBlock: _remove_block,
    AddPageNumber: _add_page_number,
    SetWatermark: _set_watermark,
    RemoveWatermark: _remove_watermark,
    AddLogo: _add_logo,
}


def apply_operations(
    definition: Doc,
    operations: Sequence[Operation],
    catalog: CatalogView,
    *,
    logos: CompanyLogos | None = None,
) -> tuple[Doc, list[str]]:
    """Aplica as operações em ordem sobre uma cópia do documento: (documento novo, resumos).

    `logos`: as logos das empresas, vindas do banco — para marca d’água e logo.
    Uma operação com problema interrompe tudo (`OperationError` com o índice dela): a proposta é
    aplicada inteira ou não é aplicada.
    """
    editor = _Editor(copy.deepcopy(definition), catalog, logos)
    summaries: list[str] = []
    for index, operation in _grouping_first(definition, operations):
        try:
            summaries.append(_APPLY[type(operation)](editor, operation))
        except OperationError as exc:
            exc.index = index
            raise
    return editor.doc, summaries


def _needs_groups(operation: Operation) -> bool:
    if isinstance(operation, AddTotal):
        return operation.where != "report"
    if isinstance(operation, SetSummary):
        return operation.on
    return isinstance(operation, AddGroupFilter | SetGroupOrder | AddChart)


def _grouping_first(
    definition: Doc, operations: Sequence[Operation]
) -> list[tuple[int, Operation]]:
    """As operações na ordem de aplicar, com o índice original (para apontar a que falhou). A IA
    às vezes pede o total por grupo antes do agrupamento: o agrupamento passa para antes dele,
    se tudo o que ele usa já existe ali (campo do catálogo, ou chave já no relatório ou criada
    antes)."""
    ordered = list(enumerate(operations))
    dataset = definition["data"]["datasets"][0]
    known = {item["key"] for item in [*dataset.get("fields", []), *dataset.get("calculated", [])]}
    for index, operation in list(ordered):
        if not isinstance(operation, SetGrouping):
            continue
        current = next(i for i, (original, _) in enumerate(ordered) if original == index)
        first = next(
            (i for i, (_, other) in enumerate(ordered[:current]) if _needs_groups(other)), None
        )
        if first is None:
            continue
        keys = known | {
            str(other.key)
            for _, other in ordered[:first]
            if isinstance(other, AddCalculation) and other.key
        }
        if all(item.field is not None or item.key in keys for item in operation.fields):
            ordered.insert(first, ordered.pop(current))
    return ordered


# Leitura do relatório com os nomes do catálogo (usada também no contexto da IA).
ReportReader = _Editor
