import json
import math
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Client,
    CurrentPrincipal,
    DbSession,
    Limiter,
    Principal,
    SettingsDep,
    require_permission,
)
from app.copilot.conversations import ConversationService
from app.copilot.logos import CompanyLogos
from app.copilot.models import CopilotMessage, CopilotProposal
from app.copilot.provider import AIProvider, CopilotUnavailableError, OnStep
from app.core.errors import AppError, PermissionDeniedError, error_body
from app.core.logging import get_logger
from app.core.rate_limit import REPORT_PREVIEW_PER_USER
from app.db import tenancy
from app.images.database_logo import DatabaseLogos
from app.permissions.catalog import Permission
from app.reports.progress import NDJSON, reload_user, wants_progress
from app.reports.service import ReportService

router = APIRouter(prefix="/copilot", tags=["copilot"])
log = get_logger("copilot")

# Montar relatórios e usar o Copilot (o Visualizador não tem nenhum dos dois).
Creator = Annotated[
    Principal, Depends(require_permission(Permission.REPORT_CREATE, Permission.COPILOT_USE))
]


class CopilotStatus(BaseModel):
    available: bool
    provider: str | None
    model: str | None
    daily_limit: int


@router.get("/status", response_model=CopilotStatus)
async def copilot_status(
    request: Request, settings: SettingsDep, principal: CurrentPrincipal
) -> CopilotStatus:
    """O Copilot está ligado para esta pessoa? (A tela esconde o Copilot quando não está.)"""
    provider: AIProvider | None = request.app.state.ai_provider
    allowed = principal.has(Permission.COPILOT_USE) and principal.has(Permission.REPORT_CREATE)
    return CopilotStatus(
        available=provider is not None and allowed,
        provider=provider.name if provider else None,
        model=provider.model if provider else None,
        daily_limit=settings.copilot_daily_limit,
    )


class OpenIn(BaseModel):
    # Sem relatório: conversa sobre um rascunho ainda não salvo.
    report_id: uuid.UUID | None = None


class ProposalOut(BaseModel):
    id: uuid.UUID
    status: str
    summaries: list[str]
    base_version: int | None
    result_version: int | None


class NumberOut(BaseModel):
    """Resposta com número: o que ele é, como foi contado e a conta (para ver a lista)."""

    label: str
    summaries: list[str]
    definition: dict[str, Any]
    # Só na resposta do pedido; numa conversa reaberta, roda de novo (`.../number`).
    value: str | None = None


class MessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    kind: str | None
    created_at: datetime
    proposal: ProposalOut | None
    number: NumberOut | None = None


class ConversationOut(BaseModel):
    id: uuid.UUID
    report_id: uuid.UUID | None
    messages: list[MessageOut]


class SendIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    # O documento como está no editor (pode ainda não estar completo, ex.: sem tabela base).
    definition: dict[str, Any]
    # A versão do relatório aberta no editor (obrigatória em relatório salvo).
    base_version: int | None = Field(default=None, ge=1)


class SendOut(BaseModel):
    question: MessageOut
    answer: MessageOut
    # O documento com a proposta aplicada (para a prévia); nada é salvo até “Aplicar”.
    definition: dict[str, Any] | None
    remaining_today: int | None


class DecisionOut(BaseModel):
    proposal: ProposalOut
    # Versão criada (aplicar ou desfazer num relatório salvo).
    version: int | None = None
    # Aplicar num rascunho: o documento novo, para a tela.
    definition: dict[str, Any] | None = None


def _proposal_out(proposal: CopilotProposal) -> ProposalOut:
    return ProposalOut(
        id=proposal.id,
        status=proposal.status,
        summaries=proposal.summaries,
        base_version=proposal.base_version,
        result_version=proposal.result_version,
    )


def _message_out(
    message: CopilotMessage, proposal: CopilotProposal | None, value: str | None = None
) -> MessageOut:
    number = message.number
    return MessageOut(
        id=message.id,
        role="user" if message.role == "user" else "assistant",
        content=message.content,
        kind=message.kind,
        created_at=message.created_at,
        proposal=_proposal_out(proposal) if proposal else None,
        number=NumberOut(**number, value=value) if number else None,
    )


def _service(principal: Principal, session: DbSession, client: Client) -> ConversationService:
    return ConversationService(session, principal.user, principal.permissions, client)


@router.post("/conversations", response_model=ConversationOut)
async def open_conversation(
    body: OpenIn, principal: Creator, session: DbSession, client: Client
) -> ConversationOut:
    """Abre a conversa da pessoa sobre o relatório (a mais recente) ou começa uma."""
    service = _service(principal, session, client)
    conversation = await service.open(body.report_id)
    return ConversationOut(
        id=conversation.id,
        report_id=conversation.report_id,
        messages=[_message_out(m, p) for m, p in await service.messages(conversation)],
    )


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=SendOut,
    responses={200: {"content": {NDJSON: {}}}},
)
async def send_message(
    conversation_id: uuid.UUID,
    body: SendIn,
    request: Request,
    principal: Creator,
    session: DbSession,
    client: Client,
    settings: SettingsDep,
    limiter: Limiter,
) -> SendOut | StreamingResponse:
    """Pedido em linguagem natural → resposta do Copilot (e, se for o caso, uma proposta).

    A IA recebe só o catálogo (nomes e tipos) e o resumo do relatório — nunca registros nem
    credenciais. Nada é aplicado: a proposta espera “Aplicar”.

    Com `Accept: application/x-ndjson`, a resposta vem linha a linha: cada passo do trabalho
    (`{"type": "step", "text": "Procurando “salário” nas tabelas"}`) e, no fim, o resultado
    (`{"type": "result", ...}`) ou o erro (`{"type": "error", "status": ..., "error": {...}}`).
    """
    provider: AIProvider | None = request.app.state.ai_provider
    if provider is None:
        raise CopilotUnavailableError()
    # A conversa é conferida antes: conversa de outra pessoa é 404, sem abrir o fluxo.
    await _service(principal, session, client).get(conversation_id)

    async def send(own: AsyncSession, on_step: OnStep | None) -> SendOut:
        user = principal.user if own is session else await reload_user(own, principal.user.id)
        service = ConversationService(own, user, principal.permissions, client)
        database_logos = DatabaseLogos(own, settings, user, client)

        async def logos(source_id: uuid.UUID, fetch: bool) -> CompanyLogos:
            try:
                return await database_logos.get(source_id, fetch=fetch)
            except AppError:
                return CompanyLogos()  # banco de outra organização ou que sumiu: sem logo

        # Resposta com número: só quem pode rodar relatórios vê o número (a conta lê os dados).
        reports = ReportService(own, settings, user, client)
        counter = reports.number if principal.has(Permission.REPORT_RUN) else None
        exchange = await service.send(
            await service.get(conversation_id),
            body.message.strip(),
            body.definition,
            body.base_version,
            provider=provider,
            limiter=limiter,
            daily_max=settings.copilot_daily_limit,
            on_step=on_step,
            logos=logos,
            counter=counter,
        )
        return SendOut(
            question=_message_out(exchange.question, None),
            answer=_message_out(exchange.answer, exchange.proposal, exchange.value),
            definition=exchange.proposal.definition if exchange.proposal else None,
            remaining_today=exchange.remaining_today,
        )

    if wants_progress(request):
        return steps_response(request, send)
    return await send(session, None)


class NumberValueOut(BaseModel):
    value: str


@router.post("/messages/{message_id}/number", response_model=NumberValueOut)
async def count_again(
    message_id: uuid.UUID,
    principal: Creator,
    session: DbSession,
    client: Client,
    settings: SettingsDep,
    limiter: Limiter,
) -> NumberValueOut:
    """Roda de novo a conta de uma resposta com número (o número não fica guardado). Exige
    `report:run`: o número vem dos dados, como um relatório."""
    if not principal.has(Permission.REPORT_RUN):
        raise PermissionDeniedError(details={"missing_permissions": ["report:run"]})
    await limiter.hit(REPORT_PREVIEW_PER_USER, str(principal.user.id))
    number = await _service(principal, session, client).number(message_id)
    reports = ReportService(session, settings, principal.user, client)
    return NumberValueOut(value=await reports.number(number["definition"]))


def steps_response(
    request: Request, work: Callable[[AsyncSession, OnStep], Awaitable[BaseModel]]
) -> StreamingResponse:
    """Roda `work` mandando cada passo e, no fim, o resultado (ou o erro), linha a linha.

    O trabalho usa uma sessão de banco própria: a resposta continua depois que a rota volta. Se
    quem pediu fechar a conexão, o trabalho (e a chamada à IA) é cancelado.
    """
    factory = request.app.state.session_factory
    scope = tenancy.scope_info(tenancy.organization(request.state.organization_id))

    async def lines() -> AsyncIterator[str]:
        send, receive = anyio.create_memory_object_stream[dict[str, Any]](math.inf)

        def step(text: str) -> None:
            send.send_nowait({"type": "step", "text": text})

        async def produce() -> None:
            async with send:
                try:
                    async with factory(info=scope) as own:
                        result = await work(own, step)
                    await send.send({"type": "result", **result.model_dump(mode="json")})
                except AppError as exc:
                    error = error_body(exc.code, exc.message, exc.details)
                    await send.send({"type": "error", "status": exc.status_code, **error})
                except Exception:
                    log.exception("copilot_stream_failed")
                    error = error_body("internal_error", "Erro inesperado no Copilot.")
                    await send.send({"type": "error", "status": 500, **error})

        async with anyio.create_task_group() as group:
            group.start_soon(produce)
            try:
                async with receive:
                    async for event in receive:
                        yield json.dumps(event, ensure_ascii=False, default=str) + "\n"
            except BaseException:
                group.cancel_scope.cancel()
                raise

    return StreamingResponse(
        lines(),
        media_type=NDJSON,
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/proposals/{proposal_id}/apply", response_model=DecisionOut)
async def apply_proposal(
    proposal_id: uuid.UUID, principal: Creator, session: DbSession, client: Client
) -> DecisionOut:
    """Aplica a proposta: versão nova do relatório (feita pelo Copilot) ou, num rascunho, o
    documento para a tela. Recusa se o relatório mudou depois da proposta."""
    proposal = await _service(principal, session, client).apply(proposal_id)
    return DecisionOut(
        proposal=_proposal_out(proposal),
        version=proposal.result_version,
        definition=proposal.definition,
    )


@router.post("/proposals/{proposal_id}/reject", response_model=DecisionOut)
async def reject_proposal(
    proposal_id: uuid.UUID, principal: Creator, session: DbSession, client: Client
) -> DecisionOut:
    proposal = await _service(principal, session, client).reject(proposal_id)
    return DecisionOut(proposal=_proposal_out(proposal))


@router.post("/proposals/{proposal_id}/undo", response_model=DecisionOut)
async def undo_proposal(
    proposal_id: uuid.UUID, principal: Creator, session: DbSession, client: Client
) -> DecisionOut:
    """Volta o relatório à versão de antes da proposta (cria uma versão nova)."""
    proposal, version = await _service(principal, session, client).undo(proposal_id)
    return DecisionOut(proposal=_proposal_out(proposal), version=version)
