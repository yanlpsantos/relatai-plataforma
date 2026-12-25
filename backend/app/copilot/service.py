"""O ciclo do Copilot: pedido → (a IA lê o catálogo) → proposta conferida → resposta.

1. Monta o contexto (regras, resumo do relatório e catálogo — ver `context.py`).
2. Chama a IA com as ferramentas de leitura e as de operação.
3. Leituras (`search_catalog`, `get_table`) são respondidas e a IA continua.
4. Operações viram uma proposta, conferida inteira (`validator.check_proposal`). Recusada, o motivo
   volta para a IA corrigir — até `MAX_FIXES` vezes.
5. Só texto: é uma resposta (pergunta de volta, explicação ou recusa).
6. Pergunta com um número (“quantos ativos temos hoje?”): a IA monta a conta (`answer_number`), que
   é conferida como um relatório à parte; o RelatAI roda e devolve o número só para a tela — a IA
   nunca vê o resultado (nem depois, no histórico da conversa).

Nada é gravado: a proposta volta para a tela, que mostra os resumos e pede confirmação (aplicar e
guardar a conversa ficam em `conversations`). Limite de mensagens por pessoa por dia
(`RELATAI_COPILOT_DAILY_LIMIT`), contando a partir da meia-noite de Brasília.
"""

import re
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.copilot.catalog_view import CatalogView, load_catalog_view
from app.copilot.context import READ_TOOL_NAMES, READ_TOOLS, run_read_tool, system_prompt
from app.copilot.logos import CompanyLogos
from app.copilot.operations import AddLogo, SetWatermark, tool_specs
from app.copilot.provider import AIProvider, ChatMessage, OnStep
from app.copilot.validator import asks_number, check_number, check_proposal, parse_calls
from app.core.errors import AppError
from app.core.logging import get_logger
from app.core.rate_limit import Limit, RateLimiter, RateLimitExceededError

log = get_logger("copilot")

# Chamadas à IA por pedido (leituras + tentativas) e correções de uma proposta recusada.
MAX_STEPS = 6
MAX_FIXES = 3
DAY_SECONDS = 24 * 3600
NUDGE = (
    "Nada foi aplicado ainda: a proposta anterior foi recusada. Chame agora as operações "
    "corrigidas (a lista completa do pedido), em vez de só responder em texto."
)
CLAIM_NUDGE = (
    "Nada foi aplicado ainda: você respondeu só em texto, sem chamar nenhuma operação. Se o "
    "pedido é para mudar o relatório, chame agora as operações (a lista completa do pedido); "
    "se não é, responda de novo só em texto."
)
# A IA às vezes diz em texto que fez (“Adicionei…”, “Proponho…”) ou que vai fazer (“Vou
# montar…”) sem chamar operação nenhuma.
CLAIMS = re.compile(
    r"\b(proponho|propus|adicionei|incluí|coloquei|removi|tirei|alterei|mudei|troquei|"
    r"filtrei|ordenei|agrupei|criei|deixei|renomeei|apliquei|configurei|inseri|montei|ajustei|defini|"
    r"preparei|fiz|gerei|organizei|separei|calculei|formatei|juntei|contei|"
    r"(vou|vamos) (?!precisar|perguntar|confirmar)\w+(ar|er|ir))\b",
    re.IGNORECASE,
)
BRASILIA_OFFSET = -3 * 3600


class CopilotLimitError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "copilot_daily_limit"


@dataclass(frozen=True, slots=True)
class Turn:
    """Uma fala anterior da conversa (só o texto)."""

    role: Literal["user", "assistant"]
    text: str


@dataclass
class CopilotReply:
    # proposal: há operações conferidas para confirmar; answer: só texto; failed: não conseguiu;
    # number: a resposta é um número (a conta em `definition`, o número em `value`).
    status: Literal["proposal", "answer", "failed", "number"]
    message: str
    summaries: list[str] = field(default_factory=list)
    operations: list[dict[str, Any]] = field(default_factory=list)
    definition: dict[str, Any] | None = None
    remaining_today: int | None = None
    # Resposta com número: o que ele é (“Colaboradores ativos”) e o valor, já formatado.
    label: str | None = None
    value: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


def _changes(count: int) -> str:
    return "1 mudança" if count == 1 else f"{count} mudanças"


def read_step(name: str, arguments: dict[str, Any], catalog: CatalogView) -> str:
    """O passo de uma leitura do catálogo, como a pessoa entende."""
    if name == "search_catalog":
        query = str(arguments.get("query", "")).strip()[:60]
        return f"Procurando “{query}” nas tabelas" if query else "Procurando nas tabelas"
    if name == "list_tables":
        return "Olhando a lista de tabelas"
    if name == "find_path":
        target = catalog.table(str(arguments.get("to", "")).strip())
        return f"Procurando como chegar a {target.label if target else 'outra tabela'}"
    ref = str(arguments.get("table", "")).strip()
    table = catalog.table(ref) if ref else None
    return f"Olhando os campos de {table.label if table else ref[:60] or 'uma tabela'}"


def daily_limit(max_hits: int) -> Limit:
    return Limit("copilot:user", max_hits, DAY_SECONDS, offset_seconds=BRASILIA_OFFSET)


# As logos das empresas do banco (fonte de dados): `fetch` = buscar no banco se preciso.
LogoLoader = Callable[[uuid.UUID, bool], Awaitable[CompanyLogos]]
LOGO_OPERATIONS = (SetWatermark, AddLogo)
# Roda a conta de uma resposta com número e devolve o número formatado (ver `ReportService.number`).
Counter = Callable[[dict[str, Any]], Awaitable[str]]


def number_note(label: str) -> str:
    """O texto guardado da resposta com número — sem o número: é o que a IA lê no histórico."""
    return f"Mostrei o número: {label}."


class CopilotService:
    def __init__(
        self,
        session: AsyncSession,
        provider: AIProvider,
        *,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        limiter: RateLimiter,
        daily_max: int,
        logos: LogoLoader | None = None,
        counter: Counter | None = None,
    ) -> None:
        """`counter`: roda a conta das respostas com número (sem ele — quem não pode rodar
        relatórios —, o número não aparece)."""
        self.session = session
        self.counter = counter
        self.logo_loader = logos
        self.provider = provider
        self.organization_id = organization_id
        self.user_id = user_id
        self.limiter = limiter
        self.daily_max = daily_max

    async def _count(self, reply: CopilotReply, step: OnStep) -> None:
        """Roda a conta da resposta com número. O número vai só para a tela."""
        label = reply.label or "a conta"
        if self.counter is None or reply.definition is None:
            reply.status, reply.definition = "answer", None
            reply.message = (
                f"Montei a conta de “{label}”, mas o seu perfil não pode rodar relatórios; por "
                "isso não mostro o número."
            )
            return
        step("Contando no banco de dados")
        try:
            reply.value = await self.counter(reply.definition)
        except AppError as exc:
            reply.status, reply.definition = "failed", None
            reply.message = f"Montei a conta de “{label}”, mas não consegui rodar: {exc.message}"
            return
        reply.message = number_note(label)

    async def _hit(self) -> int:
        try:
            return await self.limiter.hit(daily_limit(self.daily_max), str(self.user_id))
        except RateLimitExceededError as exc:
            raise CopilotLimitError(
                f"Você já usou as {self.daily_max} mensagens do Copilot de hoje. "
                "Amanhã tem mais; enquanto isso, o editor funciona normalmente.",
                headers=exc.headers,
            ) from None

    async def suggest(
        self,
        definition: dict[str, Any],
        message: str,
        history: Sequence[Turn] = (),
        *,
        on_step: OnStep | None = None,
    ) -> CopilotReply:
        """`on_step` recebe, em português, cada passo do trabalho (para a tela acompanhar)."""
        step = on_step or (lambda _text: None)
        used = await self._hit()
        try:
            source_id = uuid.UUID(str(definition["data"]["datasets"][0]["source_id"]))
        except (KeyError, IndexError, TypeError, ValueError):
            return CopilotReply("failed", "Escolha antes o banco de dados do relatório.")
        step("Lendo o relatório e as tabelas do banco")
        catalog = await load_catalog_view(self.session, self.organization_id, source_id)
        # Só o que já está guardado (a busca no banco fica para quando a logo for usada).
        logos = await self.logo_loader(source_id, False) if self.logo_loader else CompanyLogos()
        system = system_prompt(definition, catalog, logos=logos, message=message)
        tools = [*READ_TOOLS, *tool_specs()]
        messages = [
            *(ChatMessage(turn.role, turn.text) for turn in history[-20:]),
            ChatMessage.user(message),
        ]
        reply = CopilotReply("failed", "")
        fixes = 0
        last_problem = ""
        step("Analisando o pedido")
        model: str | None = None  # o pedido continua no modelo que começou a responder
        nudged = False
        for _ in range(MAX_STEPS):
            result = await self.provider.generate(
                messages, system=system, tools=tools, on_step=on_step, prefer=model
            )
            model = result.model or model
            reply.input_tokens += result.input_tokens or 0
            reply.output_tokens += result.output_tokens or 0
            claimed = bool(CLAIMS.search(result.text))
            if not result.tool_calls and (fixes or claimed) and not nudged:
                # A IA às vezes só responde em texto (“Adicionei…”), sem propor nada — mais
                # depois de uma recusa: lembra uma vez que nada foi feito e pede as operações.
                nudged = True
                step("Revisando a proposta")
                messages.append(ChatMessage.assistant(result.text))
                messages.append(ChatMessage.user(NUDGE if fixes else CLAIM_NUDGE))
                continue
            if not result.tool_calls:
                reply.status, reply.message = (
                    "answer",
                    result.text.strip() or "Não entendi o pedido.",
                )
                break
            messages.append(ChatMessage.assistant(result.text, result.tool_calls))
            reads = [c for c in result.tool_calls if c.name in READ_TOOL_NAMES]
            calls = [c for c in result.tool_calls if c.name not in READ_TOOL_NAMES]
            for call in reads:
                step(read_step(call.name, call.arguments, catalog))
                answer = run_read_tool(call.name, call.arguments, definition, catalog)
                messages.append(ChatMessage.tool_result(call.id, answer))
            if not calls:
                step("Analisando o que encontrou")
                continue

            operations, errors = parse_calls(calls)
            problems = errors
            if not errors and asks_number(operations):
                step("Conferindo a conta")
                number = await check_number(
                    self.session, self.organization_id, definition, operations, catalog=catalog
                )
                if number.ok:
                    reply.status, reply.label = "number", number.label
                    reply.summaries = number.summaries
                    reply.operations = [op.model_dump(mode="json") for op in operations]
                    reply.definition = number.definition
                    for call in calls:
                        messages.append(ChatMessage.tool_result(call.id, "Conta aceita."))
                    break
                problems = number.errors
            elif not errors:
                wants_logo = any(isinstance(op, LOGO_OPERATIONS) for op in operations)
                if wants_logo and not logos.items and logos.origin and self.logo_loader:
                    step("Buscando a logo da empresa no banco")
                    logos = await self.logo_loader(source_id, True)
                step(f"Conferindo a proposta ({_changes(len(operations))})")
                check = await check_proposal(
                    self.session,
                    self.organization_id,
                    definition,
                    operations,
                    catalog=catalog,
                    logos=logos,
                )
                if check.ok:
                    reply.status = "proposal"
                    reply.message = result.text.strip() or "Proponho estas mudanças:"
                    reply.summaries = check.summaries
                    reply.operations = [op.model_dump(mode="json") for op in check.operations]
                    reply.definition = check.definition
                    for call in calls:
                        messages.append(ChatMessage.tool_result(call.id, "Proposta aceita."))
                    break
                problems = check.errors
            fixes += 1
            last_problem = problems[0]
            refusal = (
                "Proposta recusada; nada foi aplicado. Corrija e chame de novo a lista completa "
                "de operações (não responda só com texto). Problemas:\n- " + "\n- ".join(problems)
            )
            for call in calls:
                messages.append(ChatMessage.tool_result(call.id, refusal))
            if fixes >= MAX_FIXES:
                break
            step("Ajustando a proposta")
        if reply.status == "number":
            await self._count(reply, step)
        if reply.status == "failed" and not reply.message:
            reply.message = "Não consegui montar uma proposta válida para esse pedido. " + (
                f"Último problema: {last_problem}"
                if last_problem
                else "Tente explicar de outro jeito."
            )
        reply.remaining_today = max(0, self.daily_max - used) if used else None
        log.info(
            "copilot_suggest",
            status=reply.status,
            operations=len(reply.operations),
            fixes=fixes,
            input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens,
        )
        return reply
