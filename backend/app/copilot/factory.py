"""Monta o provedor de IA a partir da configuração (`RELATAI_AI_*`)."""

from app.copilot.openai_compat import OpenAICompatibleProvider
from app.copilot.provider import AIProvider
from app.core.config import AIProviderKind, Settings

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
# Modelo padrão do Gemini (está na camada gratuita); troque em RELATAI_AI_MODEL.
GEMINI_DEFAULT_MODEL = "gemini-3.8-flash"
# Reservas, em ordem, quando o principal está ocupado ou sem cota (todos na camada gratuita; cada
# um tem a sua cota e a sua fila). Os “lite” por último: muito rápidos, um pouco menos espertos.
GEMINI_FALLBACK_MODELS = (
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)
# Compatibilidade: o primeiro reserva.
GEMINI_FALLBACK_MODEL = GEMINI_FALLBACK_MODELS[0]

# Quanto o Gemini “pensa” antes de responder: pouco. Com o pensamento padrão, o primeiro passo de
# um pedido levava ~20 s; o contexto do Copilot já traz as tabelas, os campos e o relatório.
GEMINI_REASONING_EFFORT = "low"


def _reasoning(settings: Settings, default: str | None) -> str | None:
    chosen = settings.ai_reasoning_effort or default
    return None if chosen == "default" else chosen


def _reserves(settings: Settings, default: tuple[str, ...] = ()) -> list[str]:
    """`RELATAI_AI_FALLBACK_MODEL`: um ou mais modelos, separados por vírgula."""
    configured = [m.strip() for m in (settings.ai_fallback_model or "").split(",") if m.strip()]
    return configured or list(default)


def build_provider(settings: Settings) -> AIProvider | None:
    """O provedor configurado, ou `None` quando o Copilot está desligado (sem IA ou sem chave)."""
    key = settings.ai_api_key.get_secret_value() if settings.ai_api_key else None
    match settings.ai_provider:
        case AIProviderKind.GEMINI:
            if not key:
                return None
            return OpenAICompatibleProvider(
                name="Google Gemini",
                base_url=settings.ai_base_url or GEMINI_BASE_URL,
                model=settings.ai_model or GEMINI_DEFAULT_MODEL,
                fallback_model=_reserves(settings, GEMINI_FALLBACK_MODELS),
                reasoning_effort=_reasoning(settings, GEMINI_REASONING_EFFORT),
                api_key=key,
                timeout_s=settings.ai_timeout_seconds,
            )
        case AIProviderKind.OPENAI_COMPATIBLE:
            # Chave opcional: servidores locais (Ollama) costumam não pedir.
            if not settings.ai_base_url or not settings.ai_model:
                return None
            return OpenAICompatibleProvider(
                name="IA compatível com OpenAI",
                base_url=settings.ai_base_url,
                model=settings.ai_model,
                fallback_model=_reserves(settings),
                reasoning_effort=_reasoning(settings, None),
                api_key=key,
                timeout_s=settings.ai_timeout_seconds,
            )
        case _:
            return None
