"""Confere uma proposta do Copilot: as operações, aplicadas ao relatório, dão um documento válido?

Três etapas, nesta ordem (ver docs/AI_ARCHITECTURE.md):

1. cada chamada de ferramenta da IA vira uma operação conhecida, com argumentos bem formados;
2. as operações são aplicadas (puras) sobre o relatório, com o catálogo da fonte;
3. o documento final passa pela **mesma validação** de uma edição manual (`check_definition`).

Qualquer problema é devolvido em português, pronto para a IA corrigir (ou para a pessoa ler).
Nada é gravado aqui: aplicar de verdade (versão nova, auditoria) é com `conversations`.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.copilot.apply import apply_operations, number_document
from app.copilot.catalog_view import CatalogView, load_catalog_view
from app.copilot.logos import CompanyLogos
from app.copilot.operations import AnswerNumber, Operation, OperationError, parse_operation
from app.copilot.provider import ToolCall
from app.reports.validation import check_definition


@dataclass
class ProposalCheck:
    operations: list[Operation] = field(default_factory=list)
    # Um resumo por operação (“Incluir a coluna “Departamento””), na ordem.
    summaries: list[str] = field(default_factory=list)
    definition: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and self.definition is not None


def parse_calls(calls: Sequence[ToolCall]) -> tuple[list[Operation], list[str]]:
    """Chamadas de ferramenta da IA → operações (e os problemas, um por chamada inválida)."""
    operations: list[Operation] = []
    errors: list[str] = []
    for index, call in enumerate(calls):
        try:
            operations.append(parse_operation(call.name, call.arguments))
        except OperationError as exc:
            exc.index = index
            errors.append(str(exc))
    return operations, errors


def _source_id(definition: dict[str, Any]) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(definition["data"]["datasets"][0]["source_id"]))
    except (KeyError, IndexError, TypeError, ValueError):
        return None


async def check_proposal(
    session: AsyncSession,
    organization_id: uuid.UUID,
    definition: dict[str, Any],
    operations: Sequence[Operation],
    *,
    catalog: CatalogView | None = None,
    logos: CompanyLogos | None = None,
) -> ProposalCheck:
    """`logos`: as logos das empresas, vindas do banco do relatório."""
    result = ProposalCheck(operations=list(operations))
    if not operations:
        result.errors.append("A proposta não tem nenhuma operação.")
        return result
    if catalog is None:
        source_id = _source_id(definition)
        if source_id is None:
            result.errors.append("O relatório não tem banco de dados escolhido.")
            return result
        catalog = await load_catalog_view(session, organization_id, source_id)
    try:
        document, summaries = apply_operations(definition, operations, catalog, logos=logos)
    except OperationError as exc:
        result.errors.append(str(exc))
        return result
    errors, _warnings = await check_definition(session, organization_id, document)
    if errors:
        result.errors.extend(f"{issue.message} ({issue.path})" for issue in errors)
        return result
    result.definition = document
    result.summaries = summaries
    return result


def asks_number(operations: Sequence[Operation]) -> bool:
    return any(isinstance(operation, AnswerNumber) for operation in operations)


@dataclass
class NumberCheck:
    """A conta de uma resposta com número, conferida (o documento roda como um relatório)."""

    label: str = ""
    # Como a conta foi feita (“Conta: quantidade de registros de Colaboradores”, os filtros…).
    summaries: list[str] = field(default_factory=list)
    definition: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and self.definition is not None


async def check_number(
    session: AsyncSession,
    organization_id: uuid.UUID,
    definition: dict[str, Any],
    operations: Sequence[Operation],
    *,
    catalog: CatalogView,
) -> NumberCheck:
    result = NumberCheck()
    try:
        document, ask, how = number_document(definition, operations, catalog)
    except OperationError as exc:
        result.errors.append(str(exc))
        return result
    errors, _warnings = await check_definition(session, organization_id, document)
    if errors:
        result.errors.extend(f"{issue.message} ({issue.path})" for issue in errors)
        return result
    result.label, result.summaries, result.definition = ask.label.strip(), how, document
    return result
