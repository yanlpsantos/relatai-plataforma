"""IA de mentira para os testes: responde o que for combinado e guarda o que recebeu."""

from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.copilot.provider import AIResult, ChatMessage, OnStep, ToolSpec


@dataclass(frozen=True, slots=True)
class FakeCall:
    messages: tuple[ChatMessage, ...]
    system: str
    tools: tuple[ToolSpec, ...]


class FakeProvider:
    name = "IA de teste"
    model = "fake"

    def __init__(self, replies: Iterable[AIResult | str | Exception] = ()) -> None:
        self._replies: deque[AIResult | str | Exception] = deque(replies)
        self.calls: list[FakeCall] = []

    def reply(self, *replies: AIResult | str | Exception) -> None:
        self._replies.extend(replies)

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
        self.calls.append(FakeCall(tuple(messages), system, tuple(tools)))
        reply = self._replies.popleft() if self._replies else "OK"
        if isinstance(reply, Exception):
            raise reply
        return AIResult(text=reply, model=self.model) if isinstance(reply, str) else reply
