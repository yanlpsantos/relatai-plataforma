"""O que o Copilot conversa com o provedor de IA (ver docs/AI_ARCHITECTURE.md).

O resto do Copilot só conhece `AIProvider` e `AIResult`: trocar de provedor (Gemini, Claude,
modelo local…) é configuração (`RELATAI_AI_*`), não código. A IA nunca recebe credenciais de
banco nem registros — só o que o Copilot monta para ela.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from fastapi import status

from app.core.errors import AppError


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Uma ferramenta que a IA pode chamar: nome, para que serve e o JSON Schema dos argumentos."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    # Argumentos já decodificados. JSON inválido vindo da IA chega como {"__raw__": "..."}, para
    # a validação devolver o erro a ela.
    arguments: dict[str, Any]
    # O que mais o provedor mandou junto e precisa voltar igual na conversa (ex.: a “assinatura
    # de raciocínio” do Gemini 3).
    extra: dict[str, Any] = field(default_factory=dict, compare=False)


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: Literal["user", "assistant", "tool"]
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    # Em `role="tool"`: a chamada que esta mensagem responde.
    tool_call_id: str | None = None

    @classmethod
    def user(cls, content: str) -> "ChatMessage":
        return cls("user", content)

    @classmethod
    def assistant(cls, content: str, tool_calls: Sequence[ToolCall] = ()) -> "ChatMessage":
        return cls("assistant", content, tuple(tool_calls))

    @classmethod
    def tool_result(cls, call_id: str, content: str) -> "ChatMessage":
        return cls("tool", content, tool_call_id=call_id)


@dataclass(frozen=True, slots=True)
class AIResult:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    model: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


# Avisa a tela do que está acontecendo (“A IA está ocupada; tentando de novo em 5 s”).
OnStep = Callable[[str], None]


class AIProvider(Protocol):
    # Nome amigável do provedor (“Google Gemini”) e o modelo em uso.
    name: str
    model: str

    async def generate(
        self,
        messages: Sequence[ChatMessage],
        *,
        system: str,
        tools: Sequence[ToolSpec] = (),
        max_output_tokens: int = 8192,
        on_step: OnStep | None = None,
        # O modelo que já está respondendo este pedido (a conversa continua nele, se der).
        prefer: str | None = None,
    ) -> AIResult: ...


class CopilotUnavailableError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "copilot_unavailable"
    message = "O Copilot não está ligado nesta instalação."


class AIConfigError(AppError):
    """Chave recusada ou modelo inexistente: não adianta tentar de novo."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "ai_misconfigured"
    message = (
        "O Copilot está com a configuração da IA inválida (chave ou modelo). Avise o administrador."
    )


class AIQuotaError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "ai_quota_exceeded"
    message = "A cota de uso da IA acabou por agora. Tente de novo mais tarde."


class AIProviderError(AppError):
    status_code = status.HTTP_502_BAD_GATEWAY
    code = "ai_provider_error"
    message = "O serviço de IA não respondeu. Tente de novo em instantes."
