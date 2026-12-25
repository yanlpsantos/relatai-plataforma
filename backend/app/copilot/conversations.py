"""Conversas do Copilot: guardar o que foi dito, as propostas e o que a pessoa decidiu.

- Uma conversa por pessoa e relatório (a mais recente é reaberta); rascunho não salvo também
  conversa (`report_id` vazio).
- Cada pedido guarda a mensagem da pessoa e a do Copilot; uma proposta nova vence as anteriores
  ainda pendentes da mesma conversa.
- **Aplicar**: num relatório salvo, cria uma versão nova (`source=copilot`, auditada como feita
  pelo Copilot em nome da pessoa); se outra versão foi salva depois da que a pessoa tinha aberta,
  é recusado (conflito) e a proposta expira. Num rascunho, só devolve o documento para a tela.
- **Desfazer**: restaura a versão anterior (outra versão nova), se nada foi salvo depois.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import ClientInfo
from app.copilot.models import (
    MESSAGE_MAX,
    CopilotConversation,
    CopilotMessage,
    CopilotProposal,
    ProposalStatus,
)
from app.copilot.provider import AIProvider, OnStep
from app.copilot.service import CopilotReply, CopilotService, Counter, LogoLoader, Turn
from app.core.errors import AppError, ConflictError, NotFoundError, PermissionDeniedError
from app.core.rate_limit import RateLimiter
from app.permissions.catalog import Permission
from app.reports.library import ReportLibrary, VersionConflictError
from app.reports.models import NOTE_MAX
from app.users.models import User

PROPOSAL_TTL = timedelta(hours=24)
HISTORY_TURNS = 20


class ProposalClosedError(ConflictError):
    code = "proposal_closed"


class ProposalConflictError(ConflictError):
    code = "proposal_conflict"


class BaseVersionRequiredError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "base_version_required"
    message = "Informe a versão do relatório que está aberta (base_version)."


_CLOSED = {
    ProposalStatus.APPLIED: "Esta proposta já foi aplicada.",
    ProposalStatus.REJECTED: "Esta proposta foi recusada.",
    ProposalStatus.UNDONE: "Esta proposta já foi aplicada e desfeita.",
    ProposalStatus.EXPIRED: "Esta proposta não vale mais. Peça de novo ao Copilot.",
}


@dataclass
class Exchange:
    question: CopilotMessage
    answer: CopilotMessage
    proposal: CopilotProposal | None
    remaining_today: int | None
    # Resposta com número: o número (só para a tela; não é guardado).
    value: str | None = None


def _note(summaries: list[str]) -> str:
    text = "Copilot: " + "; ".join(summaries)
    return text if len(text) <= NOTE_MAX else text[: NOTE_MAX - 1] + "…"


class ConversationService:
    def __init__(
        self,
        session: AsyncSession,
        user: User,
        permissions: frozenset[str],
        client: ClientInfo,
    ) -> None:
        self.session = session
        self.user = user
        self.permissions = permissions
        self.client = client
        self.library = ReportLibrary(session, user, client)

    # --- Conversas ----------------------------------------------------------------------------

    async def open(self, report_id: uuid.UUID | None) -> CopilotConversation:
        """A conversa mais recente da pessoa sobre o relatório (criada se não houver)."""
        if report_id is not None:
            await self.library.find(report_id)  # existe, é da organização e não está arquivado
            conversation = await self.session.scalar(
                select(CopilotConversation)
                .where(
                    CopilotConversation.user_id == self.user.id,
                    CopilotConversation.report_id == report_id,
                )
                .order_by(CopilotConversation.created_at.desc())
                .limit(1)
            )
            if conversation is not None:
                return conversation
        conversation = CopilotConversation(
            organization_id=self.user.organization_id, user_id=self.user.id, report_id=report_id
        )
        self.session.add(conversation)
        await self.session.commit()
        return conversation

    async def get(self, conversation_id: uuid.UUID) -> CopilotConversation:
        conversation = await self.session.scalar(
            select(CopilotConversation).where(
                CopilotConversation.id == conversation_id,
                CopilotConversation.user_id == self.user.id,
                CopilotConversation.organization_id == self.user.organization_id,
            )
        )
        if conversation is None:
            raise NotFoundError("Conversa não encontrada.")
        return conversation

    async def messages(
        self, conversation: CopilotConversation
    ) -> list[tuple[CopilotMessage, CopilotProposal | None]]:
        rows = list(
            await self.session.scalars(
                select(CopilotMessage)
                .where(CopilotMessage.conversation_id == conversation.id)
                .order_by(CopilotMessage.created_at, CopilotMessage.role.desc())
            )
        )
        ids = {row.proposal_id for row in rows if row.proposal_id}
        proposals = (
            {
                p.id: p
                for p in await self.session.scalars(
                    select(CopilotProposal).where(CopilotProposal.id.in_(ids))
                )
            }
            if ids
            else {}
        )
        return [(row, proposals.get(row.proposal_id) if row.proposal_id else None) for row in rows]

    async def send(
        self,
        conversation: CopilotConversation,
        text: str,
        definition: dict[str, Any],
        base_version: int | None,
        *,
        provider: AIProvider,
        limiter: RateLimiter,
        daily_max: int,
        on_step: OnStep | None = None,
        logos: LogoLoader | None = None,
        counter: Counter | None = None,
    ) -> Exchange:
        if conversation.report_id is not None and base_version is None:
            raise BaseVersionRequiredError()
        history = [
            Turn("user" if m.role == "user" else "assistant", m.content)
            for m, _ in (await self.messages(conversation))[-HISTORY_TURNS:]
        ]
        service = CopilotService(
            self.session,
            provider,
            organization_id=self.user.organization_id,
            user_id=self.user.id,
            limiter=limiter,
            daily_max=daily_max,
            logos=logos,
            counter=counter,
        )
        reply = await service.suggest(definition, text, history, on_step=on_step)

        # Uma proposta nova vence as pendentes da mesma conversa.
        await self.session.execute(
            update(CopilotProposal)
            .where(
                CopilotProposal.conversation_id == conversation.id,
                CopilotProposal.status == ProposalStatus.PENDING.value,
            )
            .values(status=ProposalStatus.EXPIRED.value, decided_at=datetime.now(UTC))
        )
        question = self._message(conversation, "user", text)
        proposal = self._proposal(conversation, reply, base_version)
        answer = self._message(conversation, "assistant", reply.message, reply=reply)
        answer.provider, answer.model = provider.name, provider.model
        if reply.status == "number" and reply.definition is not None:
            answer.number = {
                "label": reply.label or "",
                "summaries": reply.summaries,
                "definition": reply.definition,
            }
        if proposal is not None:
            await self.session.flush()
            answer.proposal_id = proposal.id
        conversation.updated_at = datetime.now(UTC)
        await self.session.commit()
        return Exchange(question, answer, proposal, reply.remaining_today, reply.value)

    async def number(self, message_id: uuid.UUID) -> dict[str, Any]:
        """A conta de uma resposta com número da pessoa (para rodar de novo)."""
        message = await self.session.scalar(
            select(CopilotMessage)
            .join(CopilotConversation, CopilotConversation.id == CopilotMessage.conversation_id)
            .where(
                CopilotMessage.id == message_id,
                CopilotConversation.user_id == self.user.id,
                CopilotMessage.organization_id == self.user.organization_id,
            )
        )
        if message is None or message.number is None:
            raise NotFoundError("Resposta não encontrada.")
        return message.number

    def _message(
        self,
        conversation: CopilotConversation,
        role: str,
        content: str,
        *,
        reply: CopilotReply | None = None,
    ) -> CopilotMessage:
        message = CopilotMessage(
            organization_id=self.user.organization_id,
            conversation_id=conversation.id,
            role=role,
            content=content[:MESSAGE_MAX],
            kind=reply.status if reply else None,
            input_tokens=reply.input_tokens if reply else None,
            output_tokens=reply.output_tokens if reply else None,
        )
        self.session.add(message)
        return message

    def _proposal(
        self, conversation: CopilotConversation, reply: CopilotReply, base_version: int | None
    ) -> CopilotProposal | None:
        if reply.status != "proposal" or reply.definition is None:
            return None
        proposal = CopilotProposal(
            organization_id=self.user.organization_id,
            conversation_id=conversation.id,
            report_id=conversation.report_id,
            base_version=base_version if conversation.report_id else None,
            operations=reply.operations,
            summaries=reply.summaries,
            definition=reply.definition,
            status=ProposalStatus.PENDING.value,
        )
        self.session.add(proposal)
        return proposal

    # --- Decisões -----------------------------------------------------------------------------

    async def proposal(self, proposal_id: uuid.UUID) -> CopilotProposal:
        proposal = await self.session.scalar(
            select(CopilotProposal)
            .join(CopilotConversation, CopilotConversation.id == CopilotProposal.conversation_id)
            .where(
                CopilotProposal.id == proposal_id,
                CopilotConversation.user_id == self.user.id,
                CopilotProposal.organization_id == self.user.organization_id,
            )
            .with_for_update(of=CopilotProposal)
        )
        if proposal is None:
            raise NotFoundError("Proposta não encontrada.")
        return proposal

    def _ensure_pending(self, proposal: CopilotProposal) -> None:
        state = ProposalStatus(proposal.status)
        if (
            state is ProposalStatus.PENDING
            and datetime.now(UTC) - proposal.created_at > PROPOSAL_TTL
        ):
            proposal.status = ProposalStatus.EXPIRED.value
            state = ProposalStatus.EXPIRED
        if state is not ProposalStatus.PENDING:
            raise ProposalClosedError(_CLOSED[state])

    def _ensure_can_edit(self) -> None:
        if Permission.REPORT_EDIT.value not in self.permissions:
            raise PermissionDeniedError(details={"missing_permissions": ["report:edit"]})

    async def apply(self, proposal_id: uuid.UUID) -> CopilotProposal:
        proposal = await self.proposal(proposal_id)
        try:
            self._ensure_pending(proposal)
        except ProposalClosedError:
            await self.session.commit()  # guarda a expiração
            raise
        if proposal.report_id is not None:
            self._ensure_can_edit()
            try:
                version = await self.library.save_from_copilot(
                    proposal.report_id,
                    proposal.definition,
                    proposal.base_version or 0,
                    _note(proposal.summaries),
                    proposal.id,
                )
            except VersionConflictError as exc:
                # A conferência da versão vem antes de qualquer gravação: só a proposta muda.
                proposal.status = ProposalStatus.EXPIRED.value
                proposal.decided_at = datetime.now(UTC)
                await self.session.commit()
                raise ProposalConflictError(
                    "O relatório mudou depois desta proposta (outra versão foi salva). "
                    "Peça de novo ao Copilot.",
                    details=exc.details,
                ) from None
            proposal.result_version = version.number
        proposal.status = ProposalStatus.APPLIED.value
        proposal.decided_at = datetime.now(UTC)
        await self.session.commit()
        return proposal

    async def reject(self, proposal_id: uuid.UUID) -> CopilotProposal:
        proposal = await self.proposal(proposal_id)
        self._ensure_pending(proposal)
        proposal.status = ProposalStatus.REJECTED.value
        proposal.decided_at = datetime.now(UTC)
        await self.session.commit()
        return proposal

    async def undo(self, proposal_id: uuid.UUID) -> tuple[CopilotProposal, int]:
        """Volta o relatório à versão de antes da proposta (versão nova). Devolve o número."""
        proposal = await self.proposal(proposal_id)
        if proposal.status != ProposalStatus.APPLIED.value:
            raise ProposalClosedError("Só dá para desfazer uma proposta aplicada.")
        if proposal.report_id is None or proposal.result_version is None:
            raise ProposalClosedError("No rascunho, use “Desfazer” do editor.")
        self._ensure_can_edit()
        report = await self.library.find(proposal.report_id)
        if report.current_version != proposal.result_version:
            raise ProposalConflictError(
                f"Outra versão foi salva depois (versão {report.current_version}). "
                "Para voltar, use o histórico de versões."
            )
        proposal.status = ProposalStatus.UNDONE.value
        proposal.decided_at = datetime.now(UTC)
        detail = await self.library.restore(
            proposal.report_id,
            proposal.base_version or 0,
            proposal.result_version,
            "Desfeito: mudança do Copilot",
        )
        return proposal, detail.version.number
