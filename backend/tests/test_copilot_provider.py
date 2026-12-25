"""O provedor de IA do Copilot (formato da OpenAI, Gemini) e o estado na API."""

import json
import time
from typing import Any

import anyio
import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr

from app.copilot.factory import (
    GEMINI_BASE_URL,
    GEMINI_DEFAULT_MODEL,
    GEMINI_FALLBACK_MODELS,
    build_provider,
)
from app.copilot.fake import FakeProvider
from app.copilot.openai_compat import SKIP_SIGNATURE, OpenAICompatibleProvider
from app.copilot.provider import (
    AIConfigError,
    AIProviderError,
    AIQuotaError,
    ChatMessage,
    ToolCall,
    ToolSpec,
)
from app.core.config import AIProviderKind, Settings
from tests.conftest import UserFactory, auth_header, login

KEY = "chave-de-teste-123"
TOOL = ToolSpec(
    name="adicionar_campo",
    description="Adiciona um campo ao relatório.",
    parameters={"type": "object", "properties": {"campo": {"type": "string"}}},
)


def completion(message: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "model": "gemini-3.8-flash",
        "choices": [{"index": 0, "message": {"role": "assistant", **message}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 15},
        **extra,
    }


class Server:
    """Servidor de mentira: responde em sequência e guarda os pedidos."""

    def __init__(self, *responses: httpx.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.responses.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def body(self, index: int = 0) -> dict[str, Any]:
        value: dict[str, Any] = json.loads(self.requests[index].content)
        return value


class Clock:
    """Relógio de mentira: anda só quando o provedor “dorme” ou quando o teste manda."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def provider(
    server: Server,
    sleeps: list[float] | None = None,
    *,
    fallback: str | None = None,
    clock: Clock | None = None,
    reasoning: str | None = None,
) -> OpenAICompatibleProvider:
    clock = clock or Clock()

    async def sleep(seconds: float) -> None:
        clock.now += seconds
        if sleeps is not None:
            sleeps.append(seconds)

    return OpenAICompatibleProvider(
        name="Google Gemini",
        base_url=GEMINI_BASE_URL,
        model=GEMINI_DEFAULT_MODEL,
        fallback_model=fallback,
        reasoning_effort=reasoning,
        api_key=KEY,
        timeout_s=5,
        transport=httpx.MockTransport(server),
        sleep=sleep,
        clock=clock,
    )


async def test_envia_no_formato_da_openai_e_le_texto_e_ferramentas() -> None:
    server = Server(
        httpx.Response(
            200,
            json=completion(
                {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "c1",
                            "type": "function",
                            "function": {
                                "name": "adicionar_campo",
                                "arguments": '{"campo": "Salário"}',
                            },
                        },
                        # Sem id (acontece no Gemini) e com JSON quebrado.
                        {"type": "function", "function": {"name": "x", "arguments": "{oops"}},
                    ],
                }
            ),
        )
    )
    history = [
        ChatMessage.user("Quero o salário"),
        ChatMessage.assistant("", [ToolCall("c0", "buscar", {"q": "salário"})]),
        ChatMessage.tool_result("c0", "Campo encontrado"),
    ]
    result = await provider(server).generate(history, system="Você é o Copilot.", tools=[TOOL])

    request = server.requests[0]
    assert str(request.url) == GEMINI_BASE_URL + "chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = server.body()
    assert body["model"] == GEMINI_DEFAULT_MODEL
    assert body["messages"] == [
        {"role": "system", "content": "Você é o Copilot."},
        {"role": "user", "content": "Quero o salário"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c0",
                    "type": "function",
                    "function": {"name": "buscar", "arguments": '{"q": "salário"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c0", "content": "Campo encontrado"},
    ]
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "adicionar_campo",
                "description": "Adiciona um campo ao relatório.",
                "parameters": TOOL.parameters,
            },
        }
    ]
    assert body["tool_choice"] == "auto"

    assert result.text == ""
    assert result.tool_calls == (
        ToolCall("c1", "adicionar_campo", {"campo": "Salário"}),
        ToolCall("call_1", "x", {"__raw__": "{oops"}),
    )
    assert result.model == "gemini-3.8-flash"
    assert (result.input_tokens, result.output_tokens) == (120, 15)


async def test_so_texto_sem_ferramentas() -> None:
    server = Server(httpx.Response(200, json=completion({"content": "Olá!"})))
    result = await provider(server).generate([ChatMessage.user("oi")], system="s")
    assert result.text == "Olá!"
    assert result.tool_calls == ()
    assert "tools" not in server.body()


RESERVE = "gemini-3.5-flash"
OK = httpx.Response(200, json=completion({"content": "OK"}))


async def test_falha_passageira_tenta_de_novo() -> None:
    """Um modelo só: ocupado ou sem responder, espera pouco e tenta de novo."""
    sleeps: list[float] = []
    server = Server(httpx.Response(503), httpx.ConnectTimeout("lento"), OK)
    steps: list[str] = []
    result = await provider(server, sleeps).generate(
        [ChatMessage.user("oi")], system="s", on_step=steps.append
    )
    assert result.text == "OK"
    assert len(server.requests) == 3
    assert sleeps == [1.0, 2.0]
    # A tela fica sabendo da espera.
    assert steps == [
        "Analisando o pedido com mais calma",
        "Analisando o pedido com mais calma",
    ]


async def test_desiste_depois_das_tentativas() -> None:
    server = Server(
        httpx.Response(500),
        httpx.Response(502),
        httpx.ConnectError("caiu"),
        httpx.Response(503),
        httpx.Response(503),
        httpx.Response(503),
    )
    with pytest.raises(AIProviderError):
        await provider(server).generate([ChatMessage.user("oi")], system="s")
    assert len(server.requests) == 6


async def test_ocupado_vai_direto_ao_reserva_e_lembra() -> None:
    """Ocupado no principal: a próxima tentativa já é no reserva, sem esperar. E os próximos
    pedidos vão direto ao reserva enquanto o principal está de lado."""
    sleeps: list[float] = []
    clock = Clock()
    server = Server(httpx.Response(503), OK, OK)
    gemini = provider(server, sleeps, fallback=RESERVE, clock=clock)
    steps: list[str] = []
    result = await gemini.generate([ChatMessage.user("oi")], system="s", on_step=steps.append)
    assert result.text == "OK"
    assert [server.body(i)["model"] for i in range(2)] == [GEMINI_DEFAULT_MODEL, RESERVE]
    assert sleeps == []
    assert steps == ["Analisando o pedido"]

    # Pedido seguinte, logo depois: direto ao reserva (o principal acabou de dar “ocupado”).
    await gemini.generate([ChatMessage.user("oi")], system="s")
    assert server.body(2)["model"] == RESERVE
    # Passada a pausa, o principal volta a ser o primeiro.
    clock.now += 31
    server.responses.append(OK)
    await gemini.generate([ChatMessage.user("oi")], system="s")
    assert server.body(3)["model"] == GEMINI_DEFAULT_MODEL

    # Os dois ocupados: alterna e só espera quando os dois acabaram de falhar.
    server = Server(httpx.Response(503), httpx.Response(503), httpx.Response(503), OK)
    sleeps.clear()
    gemini = provider(server, sleeps, fallback=RESERVE)
    assert (await gemini.generate([ChatMessage.user("oi")], system="s")).text == "OK"
    assert [server.body(i)["model"] for i in range(4)] == [
        GEMINI_DEFAULT_MODEL,
        RESERVE,
        GEMINI_DEFAULT_MODEL,
        RESERVE,
    ]
    assert sleeps == [1.0, 2.0]


async def test_sem_cota_fica_de_lado() -> None:
    clock = Clock()
    day = {
        "error": {"code": 429, "message": "Quota exceeded", "details": ["GenerateRequestsPerDay"]}
    }
    server = Server(httpx.Response(429, json=day), OK, OK)
    gemini = provider(server, fallback=RESERVE, clock=clock)
    assert (await gemini.generate([ChatMessage.user("oi")], system="s")).text == "OK"
    assert [server.body(i)["model"] for i in range(2)] == [GEMINI_DEFAULT_MODEL, RESERVE]
    # Cota do dia: o principal fica de lado por bem mais que alguns minutos.
    clock.now += 30 * 60
    await gemini.generate([ChatMessage.user("oi")], system="s")
    assert server.body(2)["model"] == RESERVE

    # Cota do minuto: o tempo que o Gemini indica.
    minute = [{"error": {"code": 429, "details": [{"retryDelay": "12s"}]}}]
    server = Server(httpx.Response(429, json=minute), OK, OK)
    gemini = provider(server, fallback=RESERVE, clock=clock)
    await gemini.generate([ChatMessage.user("oi")], system="s")
    clock.now += 14
    await gemini.generate([ChatMessage.user("oi")], system="s")
    assert server.body(2)["model"] == GEMINI_DEFAULT_MODEL

    # Sem cota nos dois: erro de cota, e o pedido seguinte nem chama a IA.
    server = Server(httpx.Response(429), httpx.Response(429))
    gemini = provider(server, fallback=RESERVE, clock=clock)
    with pytest.raises(AIQuotaError):
        await gemini.generate([ChatMessage.user("oi")], system="s")
    with pytest.raises(AIQuotaError):
        await gemini.generate([ChatMessage.user("oi")], system="s")
    assert len(server.requests) == 2


async def test_quanto_a_ia_pensa() -> None:
    server = Server(OK)
    await provider(server, reasoning="low").generate([ChatMessage.user("oi")], system="s")
    assert server.body()["reasoning_effort"] == "low"
    # Servidor que não aceita o ajuste: segue sem ele (e não manda mais).
    refused = httpx.Response(400, json={"error": {"message": "Unknown name reasoning_effort"}})
    server = Server(refused, OK, OK)
    other = provider(server, reasoning="low")
    assert (await other.generate([ChatMessage.user("oi")], system="s")).text == "OK"
    await other.generate([ChatMessage.user("oi")], system="s")
    assert "reasoning_effort" not in server.body(1)
    assert "reasoning_effort" not in server.body(2)
    server = Server(OK)
    await provider(server).generate([ChatMessage.user("oi")], system="s")
    assert "reasoning_effort" not in server.body()


async def test_demorando_pergunta_a_outro_ao_mesmo_tempo() -> None:
    """O principal demora: o reserva é chamado junto e vale a primeira resposta."""

    async def slow_or_fast(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        if model == GEMINI_DEFAULT_MODEL:
            await anyio.sleep(5)  # cancelado quando o reserva responde
        return httpx.Response(200, json=completion({"content": f"de {model}"}))

    gemini = OpenAICompatibleProvider(
        name="Google Gemini",
        base_url=GEMINI_BASE_URL,
        model=GEMINI_DEFAULT_MODEL,
        fallback_model=[RESERVE, "gemini-3.5-flash-lite"],
        api_key=KEY,
        timeout_s=10,
        hedge_after=0.05,
        transport=httpx.MockTransport(slow_or_fast),
    )
    steps: list[str] = []
    started = time.perf_counter()
    result = await gemini.generate([ChatMessage.user("oi")], system="s", on_step=steps.append)
    assert result.text == f"de {RESERVE}"
    assert result.model == RESERVE
    assert time.perf_counter() - started < 2
    assert steps == ["Analisando o pedido com mais calma"]


async def test_conversa_continua_no_mesmo_modelo() -> None:
    """Dentro de um pedido, a conversa fica no modelo que começou (`prefer`); se precisar trocar,
    a assinatura de raciocínio do outro modelo é trocada pela que o Gemini aceita."""
    signed = completion(
        {
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "search_catalog", "arguments": '{"query": "x"}'},
                    "extra_content": {"google": {"thought_signature": "assinatura-do-reserva"}},
                }
            ],
        }
    )
    server = Server(httpx.Response(200, json=signed), OK, httpx.Response(503), OK)
    gemini = provider(server, fallback=RESERVE)
    first = await gemini.generate([ChatMessage.user("oi")], system="s", prefer=RESERVE)
    assert server.body(0)["model"] == RESERVE
    history = [
        ChatMessage.user("oi"),
        ChatMessage.assistant("", first.tool_calls),
        ChatMessage.tool_result("c1", "achei"),
    ]
    await gemini.generate(history, system="s", prefer=first.model)
    sent = server.body(1)
    assert sent["model"] == RESERVE
    call = sent["messages"][2]["tool_calls"][0]
    assert call["extra_content"] == {"google": {"thought_signature": "assinatura-do-reserva"}}
    assert "__model__" not in call
    # O reserva ocupado: vai ao principal, com a assinatura que ele aceita.
    await gemini.generate(history, system="s", prefer=RESERVE)
    assert [server.body(i)["model"] for i in (2, 3)] == [RESERVE, GEMINI_DEFAULT_MODEL]
    swapped = server.body(3)["messages"][2]["tool_calls"][0]
    assert swapped["extra_content"]["google"]["thought_signature"] == SKIP_SIGNATURE


async def test_modelo_inexistente_fica_de_lado() -> None:
    server = Server(httpx.Response(404, json={"error": {"message": "not found"}}), OK, OK)
    gemini = provider(server, fallback=RESERVE)
    assert (await gemini.generate([ChatMessage.user("oi")], system="s")).text == "OK"
    await gemini.generate([ChatMessage.user("oi")], system="s")
    assert [server.body(i)["model"] for i in range(3)] == [GEMINI_DEFAULT_MODEL, RESERVE, RESERVE]


@pytest.mark.parametrize(
    ("status", "error"),
    [(429, AIQuotaError), (401, AIConfigError), (403, AIConfigError), (404, AIConfigError)],
)
async def test_erros_que_nao_adianta_repetir(status: int, error: type[Exception]) -> None:
    server = Server(httpx.Response(status, json={"error": {"message": "nope"}}))
    with pytest.raises(error):
        await provider(server).generate([ChatMessage.user("oi")], system="s")
    assert len(server.requests) == 1


async def test_resposta_fora_do_formato() -> None:
    # Resposta estranha conta como falha passageira: tenta de novo e, sem jeito, desiste.
    server = Server(*[httpx.Response(200, json={"choices": []}) for _ in range(6)])
    with pytest.raises(AIProviderError):
        await provider(server).generate([ChatMessage.user("oi")], system="s")


def make_settings(settings: Settings, **values: Any) -> Settings:
    return settings.model_copy(update=values)


def test_configuracao(settings: Settings) -> None:
    # Desligado por padrão; Gemini sem chave também fica desligado.
    assert build_provider(settings) is None
    assert build_provider(make_settings(settings, ai_provider=AIProviderKind.GEMINI)) is None

    gemini = build_provider(
        make_settings(settings, ai_provider=AIProviderKind.GEMINI, ai_api_key=SecretStr(KEY))
    )
    assert gemini is not None
    assert (gemini.name, gemini.model) == ("Google Gemini", GEMINI_DEFAULT_MODEL)
    assert isinstance(gemini, OpenAICompatibleProvider)
    assert gemini.fallback_models == list(GEMINI_FALLBACK_MODELS)
    # Reservas configurados: um ou mais, separados por vírgula.
    chosen = build_provider(
        make_settings(
            settings,
            ai_provider=AIProviderKind.GEMINI,
            ai_api_key=SecretStr(KEY),
            ai_fallback_model="gemini-3.5-flash, gemini-3.5-flash-lite",
        )
    )
    assert isinstance(chosen, OpenAICompatibleProvider)
    assert chosen.fallback_models == ["gemini-3.5-flash", "gemini-3.5-flash-lite"]
    # Gemini pensa pouco por padrão (mais rápido); dá para trocar ou deixar o do modelo.
    assert gemini.reasoning_effort == "low"
    on_gemini = make_settings(
        settings, ai_provider=AIProviderKind.GEMINI, ai_api_key=SecretStr(KEY)
    )
    medium = build_provider(on_gemini.model_copy(update={"ai_reasoning_effort": "medium"}))
    assert isinstance(medium, OpenAICompatibleProvider) and medium.reasoning_effort == "medium"
    plain = build_provider(on_gemini.model_copy(update={"ai_reasoning_effort": "default"}))
    assert isinstance(plain, OpenAICompatibleProvider) and plain.reasoning_effort is None

    # Compatível com OpenAI (ex.: Ollama local): endereço e modelo obrigatórios, chave opcional.
    other = make_settings(settings, ai_provider=AIProviderKind.OPENAI_COMPATIBLE)
    assert build_provider(other) is None
    local = build_provider(
        other.model_copy(update={"ai_base_url": "http://ollama:11434/v1", "ai_model": "qwen3:14b"})
    )
    assert local is not None
    assert local.model == "qwen3:14b"


async def test_ia_de_teste() -> None:
    fake = FakeProvider(["primeira", AIQuotaError()])
    first = await fake.generate([ChatMessage.user("a")], system="s", tools=[TOOL])
    assert first.text == "primeira"
    with pytest.raises(AIQuotaError):
        await fake.generate([ChatMessage.user("b")], system="s")
    assert (await fake.generate([], system="s")).text == "OK"
    assert fake.calls[0].tools == (TOOL,)


async def test_estado_do_copilot(app: FastAPI, client: AsyncClient, make_user: UserFactory) -> None:
    token = await login(client, (await make_user(role="viewer")).email)
    assert (await client.get("/api/v1/copilot/status")).status_code == 401

    response = await client.get("/api/v1/copilot/status", headers=auth_header(token))
    off = {"available": False, "provider": None, "model": None, "daily_limit": 20}
    assert response.json() == off

    app.state.ai_provider = FakeProvider()
    # Ligado, mas o Visualizador não usa o Copilot (não monta relatórios); o Analista usa.
    response = await client.get("/api/v1/copilot/status", headers=auth_header(token))
    assert response.json()["available"] is False
    analyst = await login(client, (await make_user(role="analyst")).email)
    response = await client.get("/api/v1/copilot/status", headers=auth_header(analyst))
    assert response.json() == {
        "available": True,
        "provider": "IA de teste",
        "model": "fake",
        "daily_limit": 20,
    }
