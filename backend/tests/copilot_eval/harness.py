"""A régua da avaliação: como ler o relatório que o Copilot propôs e conferir o que se esperava.

As conferências olham o **sentido** do relatório, não o caminho que a IA fez: “só os ativos” vale
com `status = ACTIVE` ou com `status na lista [ACTIVE]`; o filtro é testado contra valores de
exemplo (quem entra e quem fica de fora). Os nomes dos campos são o caminho técnico a partir da
tabela base: `salary`, `department_id.name` (o nome do departamento pela ligação
`department_id`), `manager_id.full_name`; cálculos aparecem como `calc:<nome>`.

Duas coleções de casos (`SUITES`), as duas no banco fictício de RH: **rh**, a do dia a dia, e
**completa**, com pedidos mais difíceis.

Os casos escrevem as tabelas no schema `hr` (o do PostgreSQL); em outro banco elas estão em outro
schema (no SQL Server, `dbo`), e `localize` troca o nome antes de ir para o Copilot.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from time import perf_counter
from typing import Any, Literal

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.audit.service import ClientInfo
from app.catalog.models import CatalogColumn
from app.copilot.apply import apply_operations, number_document
from app.copilot.catalog_view import CatalogView, load_catalog_view
from app.copilot.operations import parse_operation
from app.copilot.provider import AIProvider, AIResult, ChatMessage, OnStep, ToolSpec
from app.copilot.service import CopilotReply, CopilotService, Counter, LogoLoader
from app.core.config import Settings
from app.core.errors import AppError
from app.core.rate_limit import RateLimiter
from app.images.database_logo import DatabaseLogos
from app.reports.definition import ROOT, relative_date
from app.reports.parameters import local_today
from app.reports.service import ReportService
from app.users.models import User
from tests.conftest import UserFactory, login
from tests.test_catalog import create_source, discover
from tests.test_copilot_operations import blank

Doc = dict[str, Any]
Status = Literal["proposal", "answer", "failed", "number"]
Check = Callable[["Seen"], str | None]
Call = tuple[str, dict[str, Any]]


# --- Leitura do relatório -------------------------------------------------------------------------


class Seen:
    """O relatório proposto, lido com os nomes técnicos (ver o topo do arquivo)."""

    def __init__(self, doc: Doc, schema: str = "hr", alias: str = "hr") -> None:
        self.doc = doc
        self.schema = schema  # o do banco
        self.alias = alias  # o que os casos escrevem
        self.dataset: Doc = doc["data"]["datasets"][0]

    def _path(self, join_key: str) -> list[str]:
        if join_key == ROOT:
            return []
        join = next(j for j in self.dataset.get("joins", []) if j["key"] == join_key)
        return [*self._path(join.get("source", ROOT)), "+".join(join["via"])]

    def ref_name(self, ref: Doc) -> str:
        return ".".join([*self._path(ref["table"]), ref["column"]])

    def condition_name(self, node: Doc) -> str:
        """O campo do filtro, ou `calc:Nome` quando é num cálculo."""
        return self.name(node["calc"]) if node.get("calc") else self.ref_name(node["field"])

    def name(self, key: str) -> str:
        for item in self.dataset.get("fields", []):
            if item["key"] == key:
                return self.ref_name(item["ref"])
        for item in self.dataset.get("calculated", []):
            if item["key"] == key:
                return f"calc:{item.get('label') or key}"
        for item in self.dataset.get("aggregates", []):
            if item["key"] == key:
                return f"total:{item['fn']}"
        return key

    @property
    def base(self) -> str | None:
        root = self.dataset.get("root")
        if not root:
            return None
        schema = self.alias if root["schema"] == self.schema else root["schema"]
        return f"{schema}.{root['table']}"

    def _table(self) -> Doc | None:
        return next(
            (b for b in self.doc["layout"]["body"] if b.get("type") == "data_table"),
            None,
        )

    @property
    def columns(self) -> list[str]:
        table = self._table()
        return [self.name(c["key"]) for c in table["columns"]] if table else []

    def column_title(self, name: str) -> str | None:
        table = self._table()
        for column in table["columns"] if table else []:
            if self.name(column["key"]) == name:
                return str(column.get("title") or "")
        return None

    @property
    def style(self) -> Doc:
        table = self._table()
        return dict(table.get("style", {})) if table else {}

    def conditions(self, node: Doc | None = None) -> list[Doc]:
        node = self.dataset.get("filter") if node is None else node
        if not node:
            return []
        if node["type"] == "group":
            return [c for item in node["items"] for c in self.conditions(item)]
        return [node]

    def accepts(self, name: str, value: Any) -> bool:
        """Um registro com `name = value` passa nos filtros? Condições em outros campos e as
        perguntadas ao rodar não decidem (contam como “passa”)."""

        def walk(node: Doc) -> bool | None:
            if node["type"] == "group":
                results = [r for r in (walk(item) for item in node["items"]) if r is not None]
                if not results:
                    return None
                return all(results) if node.get("op", "and") == "and" else any(results)
            if self.condition_name(node) != name or "param" in node:
                return None
            return _matches(node["operator"], value, _resolved(node.get("value")))

        root = self.dataset.get("filter")
        return True if not root else walk(root) is not False

    @property
    def group_by(self) -> list[str]:
        return [self.name(key) for key in self.dataset.get("group_by", [])]

    @property
    def sort(self) -> list[tuple[str, str]]:
        return [(self.name(s["key"]), s["dir"]) for s in self.dataset.get("sort", [])]

    @property
    def totals(self) -> list[tuple[str, str | None, str]]:
        """(função, campo, onde aparece)."""
        return [
            (a["fn"], self.name(a["of"]) if a.get("of") else None, a.get("scope", "report"))
            for a in self.dataset.get("aggregates", [])
        ]

    @property
    def title(self) -> str:
        for block in self.doc["layout"]["body"]:
            if block.get("type") == "heading" and block.get("level", 1) == 1:
                return "".join(part.get("text", "") for part in block.get("content", []))
        return ""

    def blocks(self, area: str) -> list[str]:
        return [str(b.get("type")) for b in self.doc["layout"].get(area, [])]

    def calculations(self) -> list[tuple[str, set[str]]]:
        """(nome, campos usados na conta) de cada cálculo."""

        def refs(value: Any) -> set[str]:
            if isinstance(value, list):
                return {name for item in value for name in refs(item)}
            if not isinstance(value, dict):
                return set()
            found = {name for item in value.values() for name in refs(item)}
            ref = value.get("field")
            if isinstance(ref, dict) and "column" in ref and "table" in ref:
                found.add(self.ref_name(ref))
            return found

        return [
            (f"calc:{c.get('label') or c['key']}", refs(c["expr"]))
            for c in self.dataset.get("calculated", [])
        ]


def _number(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _resolved(value: Any) -> Any:
    """Data relativa (“hoje − 90 dias”) como a data de hoje em Brasília (AAAA-MM-DD)."""
    if isinstance(value, list):
        return [_resolved(item) for item in value]
    if isinstance(value, dict) and "relative" in value:
        day = relative_date(value["relative"], local_today(), int(value.get("days") or 0))
        return day.isoformat()
    return value


def _matches(operator: str, value: Any, expected: Any) -> bool:
    def same(a: Any, b: Any) -> bool:
        x, y = _number(a), _number(b)
        return x == y if x is not None and y is not None else str(a).lower() == str(b).lower()

    def order(a: Any, b: Any) -> int:
        x, y = _number(a), _number(b)
        left, right = (x, y) if x is not None and y is not None else (str(a), str(b))
        return (left > right) - (left < right)  # type: ignore[operator]

    if operator == "is_empty":
        return value is None
    if operator == "is_not_empty":
        return value is not None
    if value is None:
        return False
    match operator:
        case "equals":
            return same(value, expected)
        case "not_equals":
            return not same(value, expected)
        case "in_list":
            return any(same(value, item) for item in expected)
        case "greater_than":
            return order(value, expected) > 0
        case "greater_or_equal":
            return order(value, expected) >= 0
        case "less_than":
            return order(value, expected) < 0
        case "less_or_equal":
            return order(value, expected) <= 0
        case "between":
            return order(value, expected[0]) >= 0 and order(value, expected[1]) <= 0
        case "contains":
            return str(expected).lower() in str(value).lower()
        case "starts_with":
            return str(value).lower().startswith(str(expected).lower())
        case "ends_with":
            return str(value).lower().endswith(str(expected).lower())
    return False


# --- Conferências ---------------------------------------------------------------------------------


def base_is(table: str) -> Check:
    return lambda s: None if s.base == table else f"tabela base {s.base}, esperava {table}"


def has_columns(*names: str) -> Check:
    def check(s: Seen) -> str | None:
        missing = [n for n in names if n not in s.columns]
        return f"faltou a coluna {', '.join(missing)} (colunas: {s.columns})" if missing else None

    return check


def lacks_columns(*names: str) -> Check:
    def check(s: Seen) -> str | None:
        extra = [n for n in names if n in s.columns]
        return f"a coluna {', '.join(extra)} não devia estar" if extra else None

    return check


def first_column(name: str) -> Check:
    def check(s: Seen) -> str | None:
        first = s.columns[0] if s.columns else None
        return None if first == name else f"primeira coluna {first}, esperava {name}"

    return check


def column_titled(name: str, title: str) -> Check:
    def check(s: Seen) -> str | None:
        shown = s.column_title(name)
        if (shown or "").strip().lower() == title.lower():
            return None
        return f"a coluna {name} tem o título “{shown}”, esperava “{title}”"

    return check


def selects(name: str, *, include: Sequence[Any], exclude: Sequence[Any]) -> Check:
    """Há filtro em `name` e ele deixa passar `include` e barra `exclude`."""

    def check(s: Seen) -> str | None:
        if not any(s.condition_name(c) == name for c in s.conditions()):
            return f"sem filtro em {name}"
        wrong = [v for v in include if not s.accepts(name, v)]
        wrong += [v for v in exclude if s.accepts(name, v)]
        return f"o filtro em {name} erra com {wrong}" if wrong else None

    return check


def relative_in(name: str) -> Check:
    """O filtro em `name` usa data relativa: acompanha o dia em que o relatório roda (não
    envelhece no relatório salvo nem no agendado)."""

    def check(s: Seen) -> str | None:
        for condition in s.conditions():
            if s.condition_name(condition) != name:
                continue
            values = condition.get("value")
            items = values if isinstance(values, list) else [values]
            if any(isinstance(item, dict) and "relative" in item for item in items):
                return None
        return f"o filtro em {name} usa data fixa, que envelhece"

    return check


def asks(*names: str) -> Check:
    """Algum filtro em um destes campos é perguntado ao rodar."""

    def check(s: Seen) -> str | None:
        if any(s.condition_name(c) in names and "param" in c for c in s.conditions()):
            return None
        return f"nenhum filtro perguntado ao rodar em {' / '.join(names)}"

    return check


def grouped_by(name: str) -> Check:
    return lambda s: None if name in s.group_by else f"agrupado por {s.group_by}, esperava {name}"


def sorted_by(name: str, direction: str) -> Check:
    def check(s: Seen) -> str | None:
        if s.sort[:1] == [(name, direction)]:
            return None
        return f"ordem {s.sort}, esperava {name} {direction}"

    return check


def has_total(functions: Sequence[str], of: str | None = None, where: Sequence[str] = ()) -> Check:
    def check(s: Seen) -> str | None:
        for fn, field_name, scope in s.totals:
            if fn in functions and field_name == of and (not where or scope in where):
                return None
        return f"faltou o total {'/'.join(functions)} de {of or 'registros'} (totais: {s.totals})"

    return check


def titled(text: str) -> Check:
    def check(s: Seen) -> str | None:
        if s.title.strip().lower() == text.lower():
            return None
        return f"título “{s.title}”, esperava “{text}”"

    return check


def landscape() -> Check:
    def check(s: Seen) -> str | None:
        orientation = s.doc.get("page", {}).get("orientation")
        return None if orientation == "landscape" else f"folha {orientation}, esperava deitada"

    return check


def block_in(area: str, kind: str) -> Check:
    return lambda s: None if kind in s.blocks(area) else f"faltou {kind} em {area}"


def table_style(**wanted: Any) -> Check:
    def check(s: Seen) -> str | None:
        wrong = {k: s.style.get(k) for k, v in wanted.items() if s.style.get(k) != v}
        return f"estilo da tabela {wrong}, esperava {wanted}" if wrong else None

    return check


def calculation_using(name: str, *, shown: bool = True) -> Check:
    def check(s: Seen) -> str | None:
        for label, used in s.calculations():
            if name in used and (not shown or label in s.columns):
                return None
        return f"nenhum cálculo com {name}{' na tabela' if shown else ''} ({s.calculations()})"

    return check


def calculation_with(fn: str, name: str) -> Check:
    """Um cálculo na tabela usa a função `fn` (ex.: interval_text, o tempo por extenso), e algum
    cálculo usa o campo `name` (a conta pode vir em mais de um cálculo)."""

    def functions(value: Any) -> set[str]:
        if isinstance(value, list):
            return {f for item in value for f in functions(item)}
        if not isinstance(value, dict):
            return set()
        found = {f for item in value.values() for f in functions(item)}
        if isinstance(value.get("fn"), str):
            found.add(value["fn"])
        return found

    def check(s: Seen) -> str | None:
        calcs = s.dataset.get("calculated", [])
        shown = [
            c
            for c in calcs
            if fn in functions(c["expr"]) and f"calc:{c.get('label') or c['key']}" in s.columns
        ]
        if not shown:
            used = [sorted(functions(c["expr"])) for c in calcs]
            return f"nenhum cálculo com {fn} na tabela ({used})"
        if not any(name in used for _, used in s.calculations()):
            return f"nenhum cálculo com {name} ({s.calculations()})"
        return None

    return check


def all_of(*checks: Check) -> Check:
    def check(s: Seen) -> str | None:
        problems = [p for c in checks if (p := c(s)) is not None]
        return "; ".join(problems) if problems else None

    return check


def watermark(opacity: int) -> Check:
    """Marca d’água com a logo (uma das imagens das logos do banco) e a intensidade pedida."""

    def check(s: Seen) -> str | None:
        mark = s.doc.get("page", {}).get("watermark")
        if not mark:
            return "sem marca d’água"
        if mark.get("opacity_pct") != opacity:
            return f"marca d’água com {mark.get('opacity_pct')}%, esperava {opacity}%"
        return None

    return check


def any_of(*checks: Check) -> Check:
    def check(s: Seen) -> str | None:
        problems = [c(s) for c in checks]
        return None if any(p is None for p in problems) else " ou ".join(p or "" for p in problems)

    return check


# --- Casos ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    id: str
    group: Literal["criar", "alterar", "recusar", "perguntar"]
    message: str
    # vazio: relatório novo, sem tabela base; colaboradores: ver `start_doc`.
    start: Literal["vazio", "colaboradores"]
    checks: tuple[Check, ...] = ()
    status: tuple[Status, ...] = ("proposal",)
    # A resposta certa (operações ou texto), para conferir a própria régua sem IA.
    gold: tuple[Call, ...] | str = ()
    # Recurso que ainda não existe: propor só a parte que dá vale, desde que a resposta diga o
    # que ficou de fora (“ainda não…”); propor outra coisa calado é erro.
    honest: bool = False
    # Confere pelo resultado: a proposta, rodada de verdade, traz as mesmas pessoas (a coluna
    # full_name) que a resposta certa — o jeito de chegar lá pode ser outro.
    same_people: bool = False
    # O mesmo, conferindo outra coluna (ex.: os cargos de uma tabela de totais por cargo).
    same_values: str | None = None
    # Resposta com número: o número da IA é o mesmo da resposta certa (rodadas de verdade).
    same_number: bool = False


@dataclass
class Env:
    source_id: str
    token: str
    schema: str
    alias: str
    organization_id: uuid.UUID
    catalog: CatalogView
    session: AsyncSession
    session_factory: async_sessionmaker[AsyncSession]
    # Quem prepara (o admin) e a configuração do teste: para buscar a logo no banco.
    user: User | None = None
    settings: Settings | None = None


# Os bancos em que a avaliação roda (o mesmo banco fictício de RH) e o schema das tabelas.
SCHEMAS = {"postgresql": "hr", "sqlserver": "dbo"}
DATABASES = tuple(SCHEMAS)
SUITES = ("rh", "completa")
SUITE_NAMES = {
    "rh": "banco fictício de RH",
    "completa": "banco fictício de RH, coleção completa",
}


def connection_for(request: pytest.FixtureRequest, database: str) -> dict[str, Any]:
    """Conexão com o banco fictício; o banco desligado (ou não criado) pula o teste."""
    if database == "sqlserver":
        engine = request.getfixturevalue("sqlserver_demo")
        return engine.connection()  # type: ignore[no-any-return]
    return request.getfixturevalue("hr_demo")  # type: ignore[no-any-return]


def localize(value: Any, schema: str) -> Any:
    """Troca `hr.<tabela>` pelo schema do banco em uso, em qualquer lugar de `value`."""
    if isinstance(value, str):
        return f"{schema}.{value[3:]}" if value.startswith("hr.") else value
    if isinstance(value, dict):
        return {key: localize(item, schema) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(localize(item, schema) for item in value)
    return value


async def prepare(
    client: AsyncClient,
    session: AsyncSession,
    session_factory: async_sessionmaker[AsyncSession],
    make_user: UserFactory,
    database: str,
    connection: dict[str, Any],
    settings: Settings | None = None,
) -> Env:
    """O banco fictício (`database`: um de `DATABASES`) descoberto numa organização de teste,
    com o CPF desligado no catálogo (campo que o Copilot não pode usar)."""
    schema = SCHEMAS[database]
    admin = await make_user(role="admin")
    token = await login(client, admin.email)
    source_id = await create_source(client, token, connection)
    await discover(client, token, source_id, [schema])
    await session.execute(
        update(CatalogColumn).where(CatalogColumn.name == "cpf").values(enabled=False)
    )
    await session.commit()
    catalog = await load_catalog_view(session, admin.organization_id, uuid.UUID(source_id))
    return Env(
        source_id,
        token,
        schema,
        "hr",
        admin.organization_id,
        catalog,
        session,
        session_factory,
        user=admin,
        settings=settings,
    )


DEPT: Doc = {"links": [{"via": ["department_id"], "table": "hr.departments"}], "column": "name"}


def start_doc(case: Case, env: Env) -> Doc:
    doc = blank(env.source_id)
    doc["data"]["datasets"][0]["root"] = None
    if case.start == "vazio":
        return doc
    # Colaboradores: nome, departamento e salário, título “Colaboradores”.
    calls: list[Call] = [
        ("set_base_table", {"table": "hr.employees"}),
        ("add_column", {"field": {"column": "full_name"}}),
        ("add_column", {"field": DEPT}),
        ("add_column", {"field": {"column": "salary"}}),
        ("set_title", {"text": "Colaboradores"}),
    ]
    operations = [parse_operation(name, localize(args, env.schema)) for name, args in calls]
    return apply_operations(doc, operations, env.catalog)[0]


# --- Rodar um caso --------------------------------------------------------------------------------


class Recorder:
    """Passa os pedidos à IA e anota cada resposta (modelo, tokens, tempo)."""

    def __init__(self, inner: AIProvider) -> None:
        self.inner = inner
        self.name = inner.name
        self.model = inner.model
        self.results: list[AIResult] = []

    async def generate(
        self,
        messages: Sequence[ChatMessage],
        *,
        system: str,
        tools: Sequence[ToolSpec] = (),
        max_output_tokens: int = 8192,
        on_step: OnStep | None = None,
        prefer: str | None = None,
    ) -> AIResult:
        result = await self.inner.generate(
            messages,
            system=system,
            tools=tools,
            max_output_tokens=max_output_tokens,
            on_step=on_step,
            prefer=prefer,
        )
        self.results.append(result)
        return result


@dataclass
class CaseResult:
    case: Case
    problems: list[str] = field(default_factory=list)
    status: str = ""
    message: str = ""
    summaries: list[str] = field(default_factory=list)
    seconds: float = 0.0
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    models: list[str] = field(default_factory=list)
    definition: Doc | None = None

    @property
    def ok(self) -> bool:
        return not self.problems


ADMITS = ("ainda não", "não consigo", "não é possível", "não dá", "não faz", "não suporta")


def judge(case: Case, reply: CopilotReply, schema: str = "hr", alias: str = "hr") -> list[str]:
    if reply.status not in case.status:
        expected = " ou ".join(case.status)
        return [f"respondeu como {reply.status}, esperava {expected}: {reply.message[:200]}"]
    if case.honest and reply.status == "proposal":
        said = reply.message.lower()
        if not any(words in said for words in ADMITS):
            return [f"propôs sem dizer o que ainda não dá: {reply.message[:200]}"]
        return []
    if reply.definition is None:
        return []
    seen = Seen(reply.definition, schema, alias)
    return [problem for check in case.checks if (problem := check(seen)) is not None]


def _logo_loader(env: Env) -> LogoLoader | None:
    """A busca da logo no banco, como no Copilot de verdade (precisa de quem e da configuração)."""
    if env.user is None or env.settings is None:
        return None
    logos = DatabaseLogos(
        env.session, env.settings, env.user, ClientInfo(ip_address=None, user_agent="avaliação")
    )
    return lambda source_id, fetch: logos.get(source_id, fetch=fetch)


async def _people(env: Env, definition: Doc, column: str = "full_name") -> set[str] | str:
    """Os valores da coluna (por padrão, os nomes) que o relatório traz, rodado de verdade; ou o
    problema."""
    if env.user is None or env.settings is None:
        return "sem quem rode o relatório"
    service = ReportService(env.session, env.settings, env.user, ClientInfo(user_agent="avaliação"))
    try:
        rendered = (await service.preview(definition, None)).model_dump()
    except AppError as exc:
        return f"o relatório não roda: {exc.message}"
    seen = Seen(definition, env.schema, env.alias)
    table = next((b for b in rendered["body"] if b["type"] == "data_table"), None)
    keys = [c["key"] for c in table["columns"]] if table else []
    index = next((i for i, key in enumerate(keys) if seen.name(key) == column), None)
    if table is None or index is None:
        return f"sem a coluna {column} para conferir o que aparece"
    names: set[str] = set()

    def walk(items: list[Doc]) -> None:
        for item in items:
            if item["type"] == "row":
                names.add(item["cells"][index]["text"])
            else:
                walk(item.get("items", []))

    walk(table["items"])
    return names


def _counter(env: Env) -> Counter | None:
    """Roda a conta das respostas com número, como no Copilot de verdade."""
    if env.user is None or env.settings is None:
        return None
    service = ReportService(env.session, env.settings, env.user, ClientInfo(user_agent="avaliação"))
    return service.number


async def _compare_number(case: Case, env: Env, value: str | None) -> list[str]:
    assert not isinstance(case.gold, str)
    counter = _counter(env)
    if counter is None:
        return ["sem quem rode a conta"]
    calls = [parse_operation(name, localize(args, env.schema)) for name, args in case.gold]
    gold, _, _ = number_document(start_doc(case, env), calls, env.catalog)
    expected = await counter(gold)
    return [] if value == expected else [f"o número deu {value}, esperava {expected}"]


async def _compare_people(case: Case, env: Env, definition: Doc) -> list[str]:
    assert not isinstance(case.gold, str)
    calls = [parse_operation(name, localize(args, env.schema)) for name, args in case.gold]
    gold, _ = apply_operations(start_doc(case, env), calls, env.catalog)
    column = case.same_values or "full_name"
    expected, got = await _people(env, gold, column), await _people(env, definition, column)
    if isinstance(got, str):
        return [got]
    if isinstance(expected, str):
        return [f"a resposta certa não roda: {expected}"]
    if got == expected:
        return []
    missing, extra = sorted(expected - got), sorted(got - expected)
    return [f"traz {len(got)}, esperava {len(expected)} (faltam {missing[:3]}, sobram {extra[:3]})"]


async def run_case(case: Case, env: Env, provider: AIProvider) -> CaseResult:
    recorder = Recorder(provider)
    service = CopilotService(
        env.session,
        recorder,
        organization_id=env.organization_id,
        user_id=uuid.uuid4(),
        limiter=RateLimiter(env.session_factory, enabled=False),
        daily_max=1000,
        logos=_logo_loader(env),
        counter=_counter(env),
    )
    result = CaseResult(case)
    started = perf_counter()
    try:
        reply = await service.suggest(start_doc(case, env), case.message)
    except AppError as exc:
        result.problems = [f"erro da IA: {exc.message}"]
        result.status = "erro"
    else:
        result.problems = judge(case, reply, env.schema, env.alias)
        result.status, result.message, result.summaries = (
            reply.status,
            reply.message,
            reply.summaries,
        )
        result.definition = reply.definition
        compare = case.same_people or case.same_values
        if compare and reply.definition is not None and not result.problems:
            result.problems = await _compare_people(case, env, reply.definition)
        if case.same_number and reply.status == "number" and not result.problems:
            result.problems = await _compare_number(case, env, reply.value)
    result.seconds = perf_counter() - started
    result.calls = len(recorder.results)
    result.input_tokens = sum(r.input_tokens or 0 for r in recorder.results)
    result.output_tokens = sum(r.output_tokens or 0 for r in recorder.results)
    result.models = list(dict.fromkeys(r.model for r in recorder.results if r.model))
    return result


# --- Relatório da avaliação -----------------------------------------------------------------------


def _seconds(value: float) -> str:
    return f"{value:.1f}".replace(".", ",") + " s"


DATABASE_NAMES = {"postgresql": "PostgreSQL", "sqlserver": "SQL Server"}


def report(
    results: Sequence[CaseResult],
    *,
    provider: str = "",
    database: str = "",
    suite: str = "rh",
    today: date | None = None,
) -> str:
    """O resultado em Markdown: o placar, por grupo, e cada caso (com o motivo dos erros)."""
    total = len(results)
    hits = sum(r.ok for r in results)
    lines = [
        f"# Avaliação do Copilot — {(today or date.today()).strftime('%d/%m/%Y')}",
        "",
    ]
    if provider:
        lines += [f"IA: {provider}", ""]
    if database:
        shown = DATABASE_NAMES.get(database, database)
        lines += [f"Banco: {shown} ({SUITE_NAMES.get(suite, suite)})", ""]
    if not total:
        return "\n".join([*lines, "Nenhum caso rodou."])
    seconds = [r.seconds for r in results]
    tokens = sum(r.input_tokens + r.output_tokens for r in results)
    lines += [
        f"**Acertos: {hits} de {total} ({hits * 100 // total}%)** · "
        f"tempo médio {_seconds(sum(seconds) / total)} (máximo {_seconds(max(seconds))}) · "
        f"{sum(r.calls for r in results)} chamadas à IA · {f'{tokens:,}'.replace(',', '.')} tokens",
        "",
    ]
    groups = list(dict.fromkeys(r.case.group for r in results))
    lines.append(
        " · ".join(
            f"{group}: {sum(r.ok for r in results if r.case.group == group)}"
            f"/{sum(1 for r in results if r.case.group == group)}"
            for group in groups
        )
    )
    lines += ["", "| | Caso | Pedido | Tempo | Chamadas | Modelo |", "|---|---|---|---|---|---|"]
    for r in results:
        mark = "✅" if r.ok else "❌"
        message = r.case.message.replace("|", "/")
        lines.append(
            f"| {mark} | {r.case.id} | {message} | {_seconds(r.seconds)} | {r.calls} "
            f"| {', '.join(r.models)} |"
        )
    failures = [r for r in results if not r.ok]
    if failures:
        lines += ["", "## O que errou", ""]
        for r in failures:
            lines.append(f"- **{r.case.id}** — {'; '.join(r.problems)}")
            if r.summaries:
                lines.append(f"  - propôs: {'; '.join(r.summaries)}")
    return "\n".join(lines) + "\n"
