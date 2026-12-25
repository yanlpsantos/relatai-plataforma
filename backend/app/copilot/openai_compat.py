"""Provedor no formato de chat da OpenAI (`POST {base_url}/chat/completions`).

Serve ao Google Gemini (endpoint compatível), à própria OpenAI e a servidores compatíveis
(Ollama, vLLM, OpenRouter…). Os logs registram provedor, modelo, tempo e tokens — nunca a chave
nem o conteúdo da conversa.

Rapidez com a camada gratuita do Gemini, que responde “ocupado” (503) e “sem cota” (429) com
frequência — cada modelo tem a sua cota e a sua fila:

- uma **lista de modelos** (o principal e os reservas, em ordem de preferência);
- falhou um modelo, a próxima tentativa vai **direto ao seguinte**, sem esperar; o que falhou fica
  **de lado** por um tempo, também nos pedidos seguintes (sem cota do dia: uma hora);
- o modelo está **demorando** (`hedge_after`): o seguinte é chamado ao mesmo tempo e vale a
  primeira resposta;
- dentro de um pedido, a conversa **fica no mesmo modelo** (`prefer`); se precisar trocar, a
  “assinatura de raciocínio” do Gemini de outro modelo é substituída pela que ele aceita.
"""

import json
import math
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

import anyio
import httpx

from app.copilot.provider import (
    AIConfigError,
    AIProviderError,
    AIQuotaError,
    AIResult,
    ChatMessage,
    OnStep,
    ToolCall,
    ToolSpec,
)
from app.core.errors import AppError
from app.core.logging import get_logger

log = get_logger("copilot")

# Chamadas por pedido à IA (somando as feitas ao mesmo tempo).
MAX_ATTEMPTS = 6
# Quantos modelos ao mesmo tempo, quando os primeiros demoram.
MAX_PARALLEL = 3
# Espera antes de insistir, só quando todos os modelos acabaram de falhar (segundos).
RETRY_DELAYS = (1.0, 2.0, 4.0)
# Quanto tempo um modelo fica de lado: ocupado/sem responder; sem cota do minuto (sem prazo
# informado); sem cota do dia.
BUSY_PAUSE = 30.0
QUOTA_MINUTE_WAIT = 60.0
QUOTA_DAY_WAIT = 3600.0
# O modelo demorou isso sem responder: chama também o seguinte (uma resposta normal com o
# pensamento “low” leva de 2 a 6 s).
HEDGE_AFTER = 8.0
# A “assinatura de raciocínio” que o Gemini aceita no lugar da de outro modelo.
SKIP_SIGNATURE = "skip_thought_signature_validator"
# Guardado junto de cada chamada de ferramenta: o modelo que a fez.
_MODEL_KEY = "__model__"


def _with_signature(extra: dict[str, Any], model: str) -> dict[str, Any]:
    """Os campos extras da chamada para mandar a `model`: assinatura de outro modelo é trocada."""
    out = {k: v for k, v in extra.items() if k != _MODEL_KEY}
    google = (out.get("extra_content") or {}).get("google") or {}
    if extra.get(_MODEL_KEY, model) != model and "thought_signature" in google:
        out["extra_content"] = {
            **out["extra_content"],
            "google": {**google, "thought_signature": SKIP_SIGNATURE},
        }
    return out


def _message(message: ChatMessage, model: str) -> dict[str, Any]:
    if message.role == "tool":
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}
    out: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        out["content"] = message.content or None
        out["tool_calls"] = [
            {
                **_with_signature(call.extra, model),
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(call.arguments, ensure_ascii=False),
                },
            }
            for call in message.tool_calls
        ]
    return out


def _tool(spec: ToolSpec) -> dict[str, Any]:
    function: dict[str, Any] = {"name": spec.name, "description": spec.description}
    # Sem argumentos: sem `parameters` (o Gemini recusa um objeto sem propriedades).
    if spec.parameters.get("properties"):
        function["parameters"] = spec.parameters
    return {"type": "function", "function": function}


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {"__raw__": str(raw)}
    return value if isinstance(value, dict) else {"__raw__": str(raw)}


def _result(data: dict[str, Any], model: str, latency_ms: int) -> AIResult:
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise AIProviderError("O serviço de IA mandou uma resposta fora do formato.") from None
    calls = tuple(
        ToolCall(
            id=str(call.get("id") or f"call_{index}"),
            name=str(call.get("function", {}).get("name", "")),
            arguments=_arguments(call.get("function", {}).get("arguments")),
            extra={
                **{k: v for k, v in call.items() if k not in {"id", "type", "function", "index"}},
                _MODEL_KEY: model,
            },
        )
        for index, call in enumerate(message.get("tool_calls") or [])
    )
    usage = data.get("usage") or {}
    return AIResult(
        text=message.get("content") or "",
        tool_calls=calls,
        # O modelo chamado (o pedido continua nele).
        model=model,
        input_tokens=usage.get("prompt_tokens"),
        output_tokens=usage.get("completion_tokens"),
        latency_ms=latency_ms,
    )


def _quota_wait(response: httpx.Response) -> float:
    """Quanto esperar por um modelo que respondeu “sem cota” (429): a cota do dia acabou (espera
    longa) ou só a do minuto (o tempo que o Gemini indica, `retryDelay`)."""
    text = response.text
    if "PerDay" in text or "per day" in text.lower():
        return QUOTA_DAY_WAIT
    found = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', text)
    header = response.headers.get("retry-after", "")
    if found:
        return min(float(found.group(1)) + 1, QUOTA_DAY_WAIT)
    if header.isdigit():
        return min(float(header), QUOTA_DAY_WAIT)
    return QUOTA_MINUTE_WAIT


@dataclass
class _Pause:
    """Um modelo fora de uso até `until` (relógio monotônico): sem cota ou ocupado."""

    until: float
    quota: bool


@dataclass
class _Outcome:
    """Como foi uma chamada a um modelo."""

    result: AIResult | None = None
    # Falha passageira (ocupado, sem responder): “http_503”, “timeout”, “network”.
    failure: str | None = None
    # Sem cota: por quanto tempo deixar o modelo de lado.
    quota_wait: float | None = None
    # O servidor não aceita o ajuste de quanto a IA pensa: tentar sem ele.
    plain: bool = False
    # Erro em que tentar de novo não adianta (chave, modelo, pedido recusado).
    fatal: AppError | None = None


class OpenAICompatibleProvider:
    """Guarda, entre os pedidos, quais modelos estão sem cota ou ocupados (ver o topo do módulo)."""

    def __init__(
        self,
        *,
        name: str,
        base_url: str,
        model: str,
        api_key: str | None,
        timeout_s: float,
        fallback_model: str | Sequence[str] | None = None,
        reasoning_effort: str | None = None,
        hedge_after: float = HEDGE_AFTER,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.model = model
        reserves = [fallback_model] if isinstance(fallback_model, str) else fallback_model or []
        self.fallback_models = list(dict.fromkeys(m for m in reserves if m and m != model))
        # Quanto a IA “pensa” antes de responder (Gemini: minimal/low/medium/high). Menos é
        # mais rápido; o contexto do Copilot já traz o que ela precisa.
        self.reasoning_effort = reasoning_effort
        self.hedge_after = hedge_after
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._timeout = timeout_s
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self._paused: dict[str, _Pause] = {}

    @property
    def fallback_model(self) -> str | None:
        """O primeiro reserva (compatibilidade)."""
        return self.fallback_models[0] if self.fallback_models else None

    @property
    def models(self) -> list[str]:
        return [self.model, *self.fallback_models]

    def _pick(self, prefer: str | None, busy: set[str], *, free_only: bool = False) -> str | None:
        """O melhor modelo agora, fora os que já estão em uso neste pedido: o preferido (o da
        conversa) ou o primeiro livre na ordem; sem nenhum livre, o ocupado que sai da pausa
        antes (a não ser com `free_only`). `None`: nenhum serve."""
        now = self._clock()
        order = self.models
        if prefer in order:
            order = [prefer, *(m for m in order if m != prefer)]
        candidates = [m for m in order if m not in busy]
        free = [m for m in candidates if m not in self._paused or self._paused[m].until <= now]
        if free or free_only:
            return free[0] if free else None
        waiting = [m for m in candidates if not self._paused[m].quota]
        return min(waiting, key=lambda m: self._paused[m].until) if waiting else None

    def _pause(self, model: str, seconds: float, *, quota: bool) -> None:
        self._paused[model] = _Pause(self._clock() + seconds, quota)

    def _all_out_of_quota(self) -> bool:
        now = self._clock()
        return all(
            m in self._paused and self._paused[m].quota and self._paused[m].until > now
            for m in self.models
        )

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
        """`prefer`: o modelo que já está respondendo este pedido (a conversa continua nele)."""
        step = on_step or (lambda _text: None)
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

        def body(model: str) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    *(_message(m, model) for m in messages),
                ],
                "max_tokens": max_output_tokens,
            }
            if tools:
                payload["tools"] = [_tool(spec) for spec in tools]
                payload["tool_choice"] = "auto"
            if self.reasoning_effort:
                payload["reasoning_effort"] = self.reasoning_effort
            return payload

        send, receive = anyio.create_memory_object_stream[tuple[str, _Outcome]](math.inf)
        with send, receive:
            return await self._race(
                send, receive, step=step, body=body, headers=headers, prefer=prefer
            )

    async def _race(
        self,
        send: Any,
        receive: Any,
        *,
        step: OnStep,
        body: Callable[[str], dict[str, Any]],
        headers: dict[str, str],
        prefer: str | None,
    ) -> AIResult:
        running: set[str] = set()
        waits = iter(RETRY_DELAYS)
        attempts = 0
        tried: list[str] = []
        answer: AIResult | None = None
        error: AppError | None = None

        async with httpx.AsyncClient(transport=self._transport, timeout=self._timeout) as client:

            async def call(model: str) -> None:
                outcome = await self._call(client, model, body(model), headers)
                send.send_nowait((model, outcome))

            async with anyio.create_task_group() as group:

                async def launch(*, hedge: bool = False) -> bool:
                    nonlocal attempts
                    if attempts >= MAX_ATTEMPTS:
                        return False
                    model = self._pick(prefer, running, free_only=hedge or bool(running))
                    if model is None:
                        return False
                    paused = self._paused.get(model)
                    if paused is not None and paused.until > self._clock():
                        # Todos acabaram de falhar: espera um pouco antes de insistir.
                        delay = next(waits, RETRY_DELAYS[-1])
                        step("Analisando o pedido com mais calma")
                        await self._sleep(delay)
                    elif hedge:
                        log.warning("ai_call_hedge", provider=self.name, model=model)
                        step("Analisando o pedido com mais calma")
                    elif tried and model not in tried:
                        log.warning("ai_call_fallback", provider=self.name, model=model)
                        step("Analisando o pedido")
                    attempts += 1
                    tried.append(model)
                    running.add(model)
                    group.start_soon(call, model)
                    return True

                await launch()
                hedging = True
                while running:
                    wait = (
                        self.hedge_after
                        if hedging and len(running) < MAX_PARALLEL and attempts < MAX_ATTEMPTS
                        else math.inf
                    )
                    with anyio.move_on_after(wait) as timer:
                        model, outcome = await receive.receive()
                    if timer.cancelled_caught:
                        # Demorando: chama também o seguinte (se houver um livre).
                        hedging = await launch(hedge=True)
                        continue
                    running.discard(model)
                    if outcome.result is not None:
                        self._paused.pop(model, None)
                        answer = outcome.result
                        break
                    if outcome.fatal is not None:
                        error = outcome.fatal
                        break
                    if outcome.plain:
                        # Este servidor não aceita o ajuste de “pensamento”: segue sem ele.
                        log.warning("ai_reasoning_unsupported", provider=self.name, model=model)
                        self.reasoning_effort = None
                        attempts -= 1
                        tried.remove(model)
                    elif outcome.quota_wait is not None:
                        # A cota é por modelo: este fica de lado; o seguinte ainda pode ter.
                        self._pause(model, outcome.quota_wait, quota=True)
                        log.warning(
                            "ai_call_quota",
                            provider=self.name,
                            model=model,
                            pause_s=round(outcome.quota_wait),
                        )
                    else:
                        log.warning(
                            "ai_call_retry",
                            provider=self.name,
                            model=model,
                            reason=outcome.failure,
                            attempt=attempts,
                        )
                        self._pause(model, BUSY_PAUSE, quota=False)
                    if not running:
                        await launch()
                group.cancel_scope.cancel()

        if answer is not None:
            return answer
        if error is not None:
            raise error
        if self._all_out_of_quota():
            raise AIQuotaError()
        raise AIProviderError()

    async def _call(
        self,
        client: httpx.AsyncClient,
        model: str,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> _Outcome:
        started = time.perf_counter()
        try:
            response = await client.post(self._url, json=payload, headers=headers)
        except httpx.TimeoutException:
            return _Outcome(failure="timeout")
        except httpx.TransportError:
            return _Outcome(failure="network")
        latency_ms = round((time.perf_counter() - started) * 1000)
        code = response.status_code
        if code < 400:
            try:
                result = _result(response.json(), model, latency_ms)
            except (AIProviderError, ValueError):
                return _Outcome(failure="bad_response")
            log.info(
                "ai_call",
                provider=self.name,
                model=model,
                latency_ms=latency_ms,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                tool_calls=len(result.tool_calls),
            )
            return _Outcome(result=result)
        if code == 429:
            return _Outcome(quota_wait=_quota_wait(response))
        if code >= 500:
            return _Outcome(failure=f"http_{code}")
        if code == 400 and "reasoning_effort" in payload and "reasoning" in response.text.lower():
            return _Outcome(plain=True)
        log.warning("ai_call_failed", provider=self.name, model=model, status=code)
        if code in (401, 403):
            return _Outcome(fatal=AIConfigError())
        if code == 404:
            # Este modelo não existe para a chave: fica de lado; os outros podem servir.
            return (
                _Outcome(quota_wait=QUOTA_DAY_WAIT)
                if len(self.models) > 1
                else _Outcome(fatal=AIConfigError())
            )
        return _Outcome(fatal=AIProviderError("O serviço de IA recusou o pedido."))
