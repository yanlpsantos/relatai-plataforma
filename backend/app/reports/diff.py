"""O que mudou entre duas versões de um relatório.

Duas listas:

- **resumo**, em linguagem simples, organizado por parte do relatório (página, perguntas, dados,
  aparência): “Campo incluído: Gestor”, “Filtro retirado: Situação é igual a ACTIVE”;
- **técnica**: cada valor que mudou, com o caminho no documento (para o editor destacar e para o
  TI), limitada a 500 itens.

Trabalha só com os documentos (JSON normalizado), sem consultar o catálogo.
"""

import difflib
from dataclasses import dataclass
from typing import Any

from app.reports.validation import OPERATOR_LABELS

MAX_TECHNICAL = 500

_BLOCK_NAMES = {
    "heading": "Título",
    "paragraph": "Texto",
    "data_table": "Tabela",
    "record_section": "Ficha",
    "page_break": "Quebra de página",
    "page_number": "Número da página",
    "image": "Imagem",
}
_AREA_NAMES = {"header": "cabeçalho", "body": "corpo", "footer": "rodapé"}
# Palavras femininas (para “incluída/retirada/alterada”).
_FEMININE = {"Junção", "Pergunta", "Tabela", "Ficha", "Quebra de página", "Imagem"}


def _gendered(noun: str, word: str) -> str:
    """`word` no masculino (“incluído”) → concordando com `noun`."""
    return word[:-1] + "a" if noun in _FEMININE else word


@dataclass(frozen=True)
class Change:
    area: str  # page | parameters | data | layout
    message: str


@dataclass(frozen=True)
class TechnicalChange:
    path: str
    before: Any
    after: Any


def _by_key(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in items}


def _ref(ref: dict[str, Any]) -> str:
    return f"{ref['table']}.{ref['column']}"


def _field_name(item: dict[str, Any]) -> str:
    source = _ref(item["ref"]) if "ref" in item else item["key"]
    return f"{item['label']} ({source})" if item.get("label") else f"{item['key']} ({source})"


def _condition(item: dict[str, Any]) -> str:
    operator = OPERATOR_LABELS.get(item["operator"], item["operator"])
    if item.get("param") is not None:
        params = item["param"] if isinstance(item["param"], list) else [item["param"]]
        target = " e ".join(f"a pergunta “{p}”" for p in params)
    elif item.get("value") is None:
        target = ""
    elif isinstance(item["value"], list):
        target = ", ".join(str(v) for v in item["value"])
    else:
        target = str(item["value"])
    return f"{_ref(item['field'])} {operator} {target}".strip()


def _conditions(group: dict[str, Any] | None) -> list[str]:
    if not group:
        return []
    found: list[str] = []
    for item in group["items"]:
        found += _conditions(item) if item.get("type") == "group" else [_condition(item)]
    return found


def _shape(group: dict[str, Any] | None) -> Any:
    """Estrutura e/ou dos filtros, sem as condições."""
    if not group:
        return None
    return (
        group.get("op", "and"),
        [_shape(i) if i.get("type") == "group" else "c" for i in group["items"]],
    )


def _keyed(
    changes: list[Change],
    area: str,
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    noun: str,
    describe: Any,
) -> None:
    old, new = _by_key(before), _by_key(after)
    added, removed, altered = (_gendered(noun, w) for w in ("incluído", "retirado", "alterado"))
    for key in new.keys() - old.keys():
        changes.append(Change(area, f"{noun} {added}: {describe(new[key])}"))
    for key in old.keys() - new.keys():
        changes.append(Change(area, f"{noun} {removed}: {describe(old[key])}"))
    for key in old.keys() & new.keys():
        if old[key] != new[key]:
            changes.append(Change(area, f"{noun} {altered}: {describe(new[key])}"))


def _dataset(changes: list[Change], before: dict[str, Any], after: dict[str, Any]) -> None:
    prefix = f"Conjunto “{after['key']}” — "

    def add(message: str) -> None:
        changes.append(Change("data", prefix + message))

    if before["source_id"] != after["source_id"]:
        add("fonte de dados trocada")
    if before["root"] != after["root"]:
        old_root = f"{before['root']['schema']}.{before['root']['table']}"
        new_root = f"{after['root']['schema']}.{after['root']['table']}"
        add(f"tabela principal: era {old_root}, agora {new_root}")
    scoped: list[Change] = []
    _keyed(
        scoped,
        "data",
        before["joins"],
        after["joins"],
        "Junção",
        lambda j: f"{j['key']} ({j['table']['table']})",
    )
    _keyed(scoped, "data", before["fields"], after["fields"], "Campo", _field_name)
    _keyed(
        scoped,
        "data",
        before["calculated"],
        after["calculated"],
        "Cálculo",
        lambda c: c.get("label") or c["key"],
    )
    _keyed(
        scoped,
        "data",
        before["aggregates"],
        after["aggregates"],
        "Total",
        lambda a: a.get("label") or a["key"],
    )
    changes.extend(Change("data", prefix + change.message) for change in scoped)

    old_filters, new_filters = _conditions(before["filter"]), _conditions(after["filter"])
    for condition in new_filters:
        if condition not in old_filters:
            add(f"filtro incluído: {condition}")
    for condition in old_filters:
        if condition not in new_filters:
            add(f"filtro retirado: {condition}")
    if _shape(before["filter"]) != _shape(after["filter"]) and set(old_filters) == set(new_filters):
        add("a combinação dos filtros (e/ou) mudou")
    if before["group_by"] != after["group_by"]:
        old_group = ", ".join(before["group_by"]) or "nenhum"
        new_group = ", ".join(after["group_by"]) or "nenhum"
        add(f"agrupamento: era {old_group}, agora {new_group}")
    if before["sort"] != after["sort"]:
        add("ordem dos registros mudou")
    if before["limit"] != after["limit"]:
        add(f"limite de linhas: era {before['limit']}, agora {after['limit']}")


def _word(block: dict[str, Any], word: str) -> str:
    return _gendered(_BLOCK_NAMES.get(block["type"], ""), word)


# Valores no meio do texto: os campos, totais e perguntas aparecem pela chave.
_INLINE_NAMES = {"current_date": "data de emissão"}


def _block_summary(block: dict[str, Any]) -> str:
    name = str(_BLOCK_NAMES.get(block["type"], block["type"]))
    if block["type"] in {"heading", "paragraph"}:
        text = "".join(
            item.get("text") or f"[{_INLINE_NAMES.get(item['type']) or item.get('key')}]"
            for item in block["content"]
        )
        return f"{name} “{text[:60]}{'…' if len(text) > 60 else ''}”"
    if block["type"] in {"data_table", "record_section"}:
        return f"{name} de “{block['dataset']}”"
    return name


def _layout(changes: list[Change], before: dict[str, Any], after: dict[str, Any]) -> None:
    for area in ("header", "body", "footer"):
        old, new = before.get(area, []), after.get(area, [])
        where = _AREA_NAMES[area]
        matcher = difflib.SequenceMatcher(
            a=[repr(b) for b in old], b=[repr(b) for b in new], autojunk=False
        )
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                continue
            removed, added = old[i1:i2], new[j1:j2]
            # Um bloco que saiu e um que entrou, do mesmo tipo, são o mesmo bloco alterado (ex.: a
            # tabela mudou e um texto entrou antes dela); sem par do mesmo tipo, saiu ou entrou.
            unmatched = list(range(len(added)))
            for old_block in removed:
                twin = next((i for i in unmatched if added[i]["type"] == old_block["type"]), None)
                if twin is None:
                    what = f"{_block_summary(old_block)} {_word(old_block, 'retirado')}"
                    changes.append(Change("layout", f"No {where}: {what}"))
                    continue
                unmatched.remove(twin)
                new_block = added[twin]
                detail = _block_change(old_block, new_block)
                what = f"{_block_summary(new_block)} {_word(new_block, 'alterado')}"
                changes.append(Change("layout", f"No {where}: {what}{detail}"))
            for block in (added[i] for i in unmatched):
                changes.append(
                    Change(
                        "layout", f"No {where}: {_block_summary(block)} {_word(block, 'incluído')}"
                    )
                )


def _block_change(before: dict[str, Any], after: dict[str, Any]) -> str:
    if before["type"] != "data_table":
        return ""
    old = [c["key"] for c in before["columns"]]
    new = [c["key"] for c in after["columns"]]
    parts = []
    if added := [k for k in new if k not in old]:
        parts.append("colunas incluídas: " + ", ".join(added))
    if removed := [k for k in old if k not in new]:
        parts.append("colunas retiradas: " + ", ".join(removed))
    if not parts and old != new:
        parts.append("ordem das colunas mudou")
    looks = ("title", "width_pct", "align", "format")
    if not parts and any(
        {k: a.get(k) for k in looks} != {k: b.get(k) for k in looks}
        for a, b in zip(before["columns"], after["columns"], strict=True)
    ):
        parts.append("títulos, larguras, alinhamento ou formato das colunas mudaram")
    if before.get("style") != after.get("style"):
        parts.append("aparência mudou")
    return f" ({'; '.join(parts)})" if parts else ""


def summarize(before: dict[str, Any], after: dict[str, Any]) -> list[Change]:
    changes: list[Change] = []
    old_page, new_page = before.get("page", {}), after.get("page", {})
    if old_page.get("orientation") != new_page.get("orientation"):
        orientation = {"portrait": "retrato", "landscape": "paisagem"}
        changes.append(
            Change("page", f"Página em {orientation.get(new_page.get('orientation'), '?')}")
        )
    if old_page.get("margins_mm") != new_page.get("margins_mm"):
        changes.append(Change("page", "Margens alteradas"))
    if old_page.get("font_size", 9) != new_page.get("font_size", 9):
        changes.append(Change("page", f"Letra tamanho {new_page.get('font_size', 9)}"))
    if old_page.get("output", "a4") != new_page.get("output", "a4"):
        shown = "planilha do Excel" if new_page.get("output") == "excel" else "folha A4"
        changes.append(Change("page", f"Formato: {shown}"))
    old_mark, new_mark = old_page.get("watermark"), new_page.get("watermark")
    if old_mark != new_mark:
        changes.append(
            Change(
                "page",
                "Marca d’água incluída"
                if not old_mark
                else "Marca d’água retirada"
                if not new_mark
                else "Marca d’água alterada",
            )
        )

    old_data, new_data = before["data"], after["data"]
    _keyed(
        changes,
        "parameters",
        old_data["parameters"],
        new_data["parameters"],
        "Pergunta",
        lambda p: f"{p['label']} ({p['key']})",
    )
    old_sets, new_sets = _by_key(old_data["datasets"]), _by_key(new_data["datasets"])
    for key in new_sets.keys() - old_sets.keys():
        changes.append(Change("data", f"Conjunto de dados incluído: {key}"))
    for key in old_sets.keys() - new_sets.keys():
        changes.append(Change("data", f"Conjunto de dados retirado: {key}"))
    for key in sorted(old_sets.keys() & new_sets.keys()):
        _dataset(changes, old_sets[key], new_sets[key])
    _layout(changes, before["layout"], after["layout"])
    return changes


def technical(before: Any, after: Any, path: str = "") -> list[TechnicalChange]:
    """Cada valor diferente, com o caminho (`data.datasets[0].limit`)."""
    found: list[TechnicalChange] = []

    def walk(a: Any, b: Any, where: str) -> None:
        if len(found) >= MAX_TECHNICAL or a == b:
            return
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(a.keys() | b.keys()):
                walk(a.get(key), b.get(key), f"{where}.{key}" if where else key)
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            for index, (x, y) in enumerate(zip(a, b, strict=True)):
                walk(x, y, f"{where}[{index}]")
        else:
            found.append(TechnicalChange(where or "(documento)", a, b))

    walk(before, after, path)
    return found
