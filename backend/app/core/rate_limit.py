"""Rate limiting de janela fixa guardado no PostgreSQL.

Serve enquanto não há Redis (a interface `RateLimiter.hit` não muda quando ele entrar). Cada
contagem usa uma transação própria e já confirmada: tentativas que terminam em erro também
contam. As chaves são gravadas como hash (não guardamos IP nem e-mail em claro).
"""

import hashlib
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import status
from sqlalchemy import String, case, delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from app.core.errors import AppError
from app.db.base import Base


class RateLimitBucket(Base):
    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[datetime]
    count: Mapped[int]


class RateLimitExceededError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"
    message = "Muitas tentativas. Aguarde alguns minutos e tente novamente."


@dataclass(frozen=True, slots=True)
class Limit:
    name: str
    max_hits: int
    window_seconds: int
    # Desloca o início das janelas (ex.: -3 h para o dia começar à meia-noite de Brasília).
    offset_seconds: int = 0


class RateLimiter:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], *, enabled: bool) -> None:
        self._session_factory = session_factory
        self._enabled = enabled

    async def hit(self, limit: Limit, identifier: str | None) -> int:
        """Conta uma tentativa e devolve quantas já houve na janela; levanta
        `RateLimitExceededError` acima do limite."""
        if not self._enabled or not identifier:
            return 0
        key = hashlib.sha256(f"{limit.name}:{identifier.strip().lower()}".encode()).hexdigest()
        now = int(datetime.now(UTC).timestamp())
        window_epoch = now - (now + limit.offset_seconds) % limit.window_seconds
        window_start = datetime.fromtimestamp(window_epoch, UTC)

        stmt = (
            insert(RateLimitBucket)
            .values(key=key, window_start=window_start, count=1)
            .on_conflict_do_update(
                index_elements=[RateLimitBucket.key],
                set_={
                    "count": case(
                        (RateLimitBucket.window_start == window_start, RateLimitBucket.count + 1),
                        else_=1,
                    ),
                    "window_start": window_start,
                },
            )
            .returning(RateLimitBucket.count)
        )
        async with self._session_factory() as session:
            count = (await session.execute(stmt)).scalar_one()
            if random.random() < 0.01:  # noqa: S311  (limpeza ocasional, não é criptografia)
                cutoff = datetime.now(UTC) - timedelta(days=1)
                await session.execute(
                    delete(RateLimitBucket).where(RateLimitBucket.window_start < cutoff)
                )
            await session.commit()

        if count > limit.max_hits:
            retry_after = window_epoch + limit.window_seconds - now
            raise RateLimitExceededError(headers={"Retry-After": str(max(retry_after, 1))})
        return int(count)


# Limites por fluxo. Ajustes aqui não exigem migração.
LOGIN_PER_IP = Limit("login:ip", 30, 300)
SIGNUP_PER_IP = Limit("signup:ip", 5, 3600)
SIGNUP_PER_EMAIL = Limit("signup:email", 3, 3600)
VERIFY_PER_IP = Limit("verify:ip", 30, 900)
RESEND_VERIFICATION_PER_IP = Limit("verify-resend:ip", 10, 3600)
RESEND_VERIFICATION_PER_EMAIL = Limit("verify-resend:email", 3, 900)
PASSWORD_FORGOT_PER_IP = Limit("password-forgot:ip", 10, 3600)
PASSWORD_FORGOT_PER_EMAIL = Limit("password-forgot:email", 3, 3600)
PASSWORD_RESET_PER_IP = Limit("password-reset:ip", 20, 900)
PASSWORD_CHANGE_PER_USER = Limit("password-change:user", 5, 900)
INVITATION_ACCEPT_PER_IP = Limit("invitation-accept:ip", 20, 900)
INVITATION_SEND_PER_USER = Limit("invitation-send:user", 30, 3600)
SCHEDULE_RUN_PER_USER = Limit("schedule-run:user", 10, 3600)
DATASOURCE_TEST_PER_USER = Limit("datasource-test:user", 30, 600)
DATASOURCE_DISCOVERY_PER_USER = Limit("datasource-discovery:user", 20, 600)
# Editar um relatório gera muitas prévias seguidas; o teto só barra abuso (cada uma consulta o
# banco do cliente).
REPORT_PREVIEW_PER_USER = Limit("report-preview:user", 120, 600)
REPORT_RUN_PER_USER = Limit("report-run:user", 120, 600)
# Lista de valores de um campo (filtros e perguntas no editor): cada uma consulta o banco.
CATALOG_VALUES_PER_USER = Limit("catalog-values:user", 60, 600)
# A lupa dos filtros: cada letra digitada (com espera) e cada “mais” é uma página.
REPORT_LOOKUP_PER_USER = Limit("report-lookup:user", 600, 600)
IMAGE_UPLOAD_PER_USER = Limit("image-upload:user", 30, 600)
