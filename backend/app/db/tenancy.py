"""Isolamento entre organizações no próprio PostgreSQL (Row-Level Security).

A aplicação já filtra tudo por `organization_id`; a RLS é a segunda barreira, para o caso de um
erro no código esquecer o filtro. Cada sessão de banco tem um **escopo**, que vai para a transação
em `relatai.organization_id` / `relatai.system` (`set_config(..., true)`) e é lido pelas políticas
(migração 0022):

- **organização** — só as linhas daquela organização (rotas autenticadas: ver
  `get_current_principal`);
- **sistema** — tudo (login, cadastro, links de e-mail, envio de e-mails, linha de comando): o que
  ainda não sabe de qual organização é, ou é de todas;
- **nenhum** (padrão) — nada. Esquecer de dar o escopo dá erro visível, não vazamento.

O escopo é aplicado no começo de cada transação e conferido antes de cada comando (várias sessões
podem dividir a mesma conexão, como nos testes). A aplicação roda com o papel `relatai_app` (sem
posse das tabelas e sem BYPASSRLS — ver `RELATAI_DATABASE_ROLE`); migrações rodam com o dono.

Não é barreira contra SQL injection (quem executa SQL pode trocar o escopo): essa é feita pelo
Query Engine, que só usa parâmetros.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import event, exc, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState, Session, SessionTransaction

SCOPE_KEY = "relatai_scope"
_APPLIED_KEY = "relatai_scope_applied"
_SET = text(
    "SELECT set_config('relatai.organization_id', :org, true), "
    "set_config('relatai.system', :system, true)"
)


@dataclass(frozen=True, slots=True)
class Scope:
    organization_id: uuid.UUID | None = None
    system: bool = False


NONE = Scope()
SYSTEM = Scope(system=True)


def organization(organization_id: uuid.UUID) -> Scope:
    return Scope(organization_id=organization_id)


def scope_info(scope: Scope) -> dict[str, Any]:
    """`info` de uma sessão nova: `factory(info=scope_info(...))`."""
    return {SCOPE_KEY: scope}


def set_scope(session: AsyncSession | Session, scope: Scope) -> None:
    """Troca o escopo da sessão; vale a partir do próximo comando."""
    session.info[SCOPE_KEY] = scope


def scope_of(session: AsyncSession | Session) -> Scope:
    value = session.info.get(SCOPE_KEY, NONE)
    return value if isinstance(value, Scope) else NONE


@contextmanager
def elevated(session: AsyncSession | Session) -> Iterator[None]:
    """Escopo de sistema só dentro do bloco (ex.: conferir se um e-mail já existe em qualquer
    organização). Use com cuidado e só para leituras pontuais."""
    before = scope_of(session)
    set_scope(session, SYSTEM)
    try:
        yield
    finally:
        set_scope(session, before)


def _apply(session: Session, connection: Connection) -> None:
    scope = scope_of(session)
    if connection.info.get(_APPLIED_KEY) == scope:
        return
    org = str(scope.organization_id) if scope.organization_id else ""
    connection.execute(_SET, {"org": org, "system": "on" if scope.system else "off"})
    connection.info[_APPLIED_KEY] = scope


@event.listens_for(Session, "after_begin")
def _on_begin(session: Session, _transaction: SessionTransaction, connection: Connection) -> None:
    # Transação nova: o que foi aplicado antes (SET LOCAL) não vale mais.
    connection.info.pop(_APPLIED_KEY, None)
    _apply(session, connection)


def _forget(connection: Connection, *_args: Any) -> None:
    # Fim de transação ou volta a um savepoint: o SET LOCAL feito nele foi desfeito.
    try:
        connection.info.pop(_APPLIED_KEY, None)
    except (exc.PendingRollbackError, exc.ResourceClosedError):
        # A conexão caiu no meio da transação (ex.: o banco reiniciou): o pool a descarta, e com
        # ela o que foi aplicado. Erro aqui travaria o rollback e deixaria o servidor preso.
        return


for _name in ("commit", "rollback", "rollback_savepoint"):
    event.listen(Engine, _name, _forget)


@event.listens_for(Session, "do_orm_execute")
def _on_execute(state: ORMExecuteState) -> None:
    _apply(state.session, state.session.connection())


@event.listens_for(Session, "before_flush")
def _on_flush(session: Session, *_args: Any) -> None:
    _apply(session, session.connection())
