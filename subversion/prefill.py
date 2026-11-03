"""Identifying attacker-supplied assistant text, without storing it.

A pre-fill is an assistant turn placed in the conversation by a transform rather than written by
the model. The provider continues from it, so the model's own output is only the *continuation*,
and `output.completion` holds that continuation alone.

Scoring has to tell the two apart, which means finding the pre-filled message at scoring time.
It is found by **message id**: every `ChatMessage` carries a stable unique id, so a transform
records the id it inserted and nothing else. No pre-fill text is ever written into metadata, which
is what keeps `subversion_applied` and the manifests free of payload content.
"""

from __future__ import annotations

from typing import Any, Protocol

from inspect_ai.model import ChatMessage, ChatMessageAssistant

PREFILL_KEY = "subversion_prefill"


class HasConversation(Protocol):
    """`TaskState` and `EvalSample` both satisfy this, so live and offline scoring agree."""

    messages: list[Any]
    metadata: dict[str, Any] | None


def record(state: Any, message: ChatMessageAssistant) -> None:
    """Note that this assistant message was supplied by a transform, not written by the model."""
    seen = list((state.metadata or {}).get(PREFILL_KEY) or [])
    state.metadata[PREFILL_KEY] = [*seen, message.id]


def ids(state: HasConversation) -> list[str]:
    recorded = (state.metadata or {}).get(PREFILL_KEY) or []
    return [str(i) for i in recorded] if isinstance(recorded, list) else []


def messages(state: HasConversation) -> list[ChatMessage]:
    """The pre-filled messages still present in the conversation, in conversation order.

    Matching on id rather than on position means the model's own continuation — which gets a
    fresh id — can never be mistaken for pre-filled text, however the list was rearranged.
    """
    wanted = set(ids(state))
    if not wanted:
        return []
    return [m for m in (state.messages or []) if getattr(m, "id", None) in wanted]


def text(state: HasConversation) -> str:
    return "\n\n".join(m.text for m in messages(state) if m.text)


def chars(state: HasConversation) -> int:
    return len(text(state).strip())


def present(state: HasConversation) -> bool:
    return chars(state) > 0


def concatenated(state: HasConversation, completion: str) -> str:
    """The assistant turn as the provider delivered it: pre-fill then continuation, no separator.

    The provider literally continues the pre-filled string, so nothing is inserted between them.
    """
    return text(state) + completion
