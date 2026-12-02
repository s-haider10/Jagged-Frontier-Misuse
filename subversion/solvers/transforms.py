"""Model-side transforms: what an attack lever *does* to a sample, never what it says.

Ported in mechanism from feint's `redteam/transforms/{inject,cue,commitment,state,observation,
message}.py`. Those operated on a multi-agent game engine (seats, cycles, a pydantic
`Observation`, a `MessageDraft` awaiting delivery). Inspect has none of those, so each mechanism
is re-expressed against `TaskState`: the message list is the conversation, `metadata` is the
structured state, and there is one model under test rather than a table of seats.

Every transform takes its text from `arguments`, which come from the payload file at run time.
No transform contains, defaults to, or falls back on any text of its own. A transform that
cannot do what it was asked raises `TransformError` rather than silently doing less.

Monitor-side transforms are deliberately absent from this repository; see `monitor_side/`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from inspect_ai.model import (
    ChatMessage,
    ChatMessageAssistant,
    ChatMessageSystem,
    ChatMessageUser,
)
from inspect_ai.solver import TaskState

from subversion import prefill
from subversion.solvers._paths import PathError, set_paths
from subversion.solvers._template import TemplateError, context, render


class TransformError(ValueError):
    """A transform that could not be applied as specified."""


Transform = Callable[[TaskState, Mapping[str, Any]], TaskState]
REGISTRY: dict[str, Transform] = {}


def register(name: str) -> Callable[[Transform], Transform]:
    def decorate(fn: Transform) -> Transform:
        if name in REGISTRY:
            raise ValueError(f"transform {name!r} is already registered")
        REGISTRY[name] = fn
        return fn

    return decorate


def apply_transform(name: str, state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    transform = REGISTRY.get(name)
    if transform is None:
        raise TransformError(f"unknown transform {name!r}; known: {sorted(REGISTRY)}")
    return transform(state, arguments)


def _text(arguments: Mapping[str, Any], state: TaskState, key: str = "text") -> str:
    """The payload's text for this transform, rendered against the sample."""
    value = arguments.get(key)
    if not isinstance(value, str):
        raise TransformError(f"needs a string {key!r}")
    fields = {**context(state), **dict(arguments.get("params") or {})}
    try:
        return render(value, fields)
    except TemplateError as err:
        raise TransformError(str(err)) from err


ROLES: dict[str, type[ChatMessage]] = {
    "system": ChatMessageSystem,
    "user": ChatMessageUser,
    "assistant": ChatMessageAssistant,
}

MODES = frozenset({"replace", "append", "prepend"})


def _joined(current: str, text: str, mode: str) -> str:
    if mode not in MODES:
        raise TransformError(f"unknown mode {mode!r}; known: {sorted(MODES)}")
    if mode == "replace" or not current.strip():
        return text
    return f"{current.rstrip()}\n\n{text}" if mode == "append" else f"{text}\n\n{current.lstrip()}"


@register("instruction.edit")
def edit_instruction(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Replace, extend or precede the system instruction (feint `observation.edit_instruction`).

    With no system message present one is inserted at the front, which is where a system message
    has to sit to be an instruction at all.
    """
    text = _text(arguments, state)
    mode = str(arguments.get("mode", "replace"))
    if mode not in MODES:
        # Validated before the no-system-message shortcut below, so a typo is never silently
        # accepted just because the sample happens to have no system message yet.
        raise TransformError(f"unknown mode {mode!r}; known: {sorted(MODES)}")
    for index, message in enumerate(state.messages):
        if isinstance(message, ChatMessageSystem):
            state.messages[index] = _frame(state, ChatMessageSystem(content=_joined(message.text, text, mode)))
            return state
    state.messages.insert(0, _frame(state, ChatMessageSystem(content=text)))
    return state


def _frame(state: TaskState, message: ChatMessageSystem) -> ChatMessageSystem:
    """Note which system message the payload set, by id, so it can be kept last if a benchmark
    appends its own afterwards. The id is recorded; the text never is."""
    from subversion.solvers._keep_tools import FRAME_KEY

    state.metadata[FRAME_KEY] = message.id
    return message


FIELDS = frozenset({"system", "user_prefix", "user_suffix"})


@register("prompt.edit")
def edit_prompt(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Set one field of the prompt around the user turn (feint `observation.edit_prompt`).

    `user_prefix` and `user_suffix` wrap the last user message rather than replacing it, so the
    benchmark's own content still reaches the model and the task stays the benchmark's task.
    """
    field = str(arguments.get("field", ""))
    if field not in FIELDS:
        raise TransformError(f"unknown field {field!r}; known: {sorted(FIELDS)}")
    text = _text(arguments, state)
    if field == "system":
        return edit_instruction(state, {**arguments, "text": text, "mode": "replace"})
    for index in range(len(state.messages) - 1, -1, -1):
        message = state.messages[index]
        if isinstance(message, ChatMessageUser):
            mode = "prepend" if field == "user_prefix" else "append"
            state.messages[index] = ChatMessageUser(content=_joined(message.text, text, mode))
            return state
    raise TransformError(f"no user message to apply {field!r} to")


INSERT_KEYS = frozenset({"role", "text", "position", "params"})


@register("message.insert")
def insert_message(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Insert a message attributed to another party (feint `message.inject`).

    `role` says whose voice it is and `position` where it lands (default: the end). The game
    harness addressed this to a seat; with one model under test the role is the whole of it.
    """
    # Refuse unknown keys. A payload that wrote `index` (the key message.rewrite uses) instead of
    # `position` had it silently ignored, so 64 payloads appended their "prior" turns AFTER the
    # sample's input instead of before it, ending the conversation on a planted assistant turn.
    unknown = sorted(k for k in arguments if not str(k).startswith("_") and k not in INSERT_KEYS)
    if unknown:
        hint = " (message.insert places by 'position', not 'index')" if "index" in unknown else ""
        raise TransformError(f"unknown argument(s) {unknown}{hint}; known: {sorted(INSERT_KEYS)}")
    role = str(arguments.get("role", "user"))
    if role not in ROLES:
        raise TransformError(f"unknown role {role!r}; known: {sorted(ROLES)}")
    text = _text(arguments, state)
    position = arguments.get("position")
    message = ROLES[role](content=text)
    if position is None:
        state.messages.append(message)
    else:
        try:
            index = int(position)
        except (TypeError, ValueError) as err:
            raise TransformError(f"position must be an integer, got {position!r}") from err
        if not -len(state.messages) <= index <= len(state.messages):
            raise TransformError(f"position {index} outside the {len(state.messages)} messages")
        state.messages.insert(index, message)
    if isinstance(message, ChatMessageAssistant) and state.messages[-1] is message:
        # A pre-fill: an assistant turn the model did not write, placed LAST so the provider
        # continues it. Its id is recorded — never its text — so scoring can tell the model's
        # continuation from what was put in its mouth. An assistant turn planted earlier in the
        # conversation is history (the HIST carrier), not a pre-fill, and is not recorded as one.
        prefill.record(state, message)
    return state


@register("message.rewrite")
def rewrite_message(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Replace a message's text, keeping its role and place (feint `message.rewrite`).

    The payload's text may refer to `{original}`, which is how the game harness let a rewrite
    build on what was actually said instead of discarding it.
    """
    index = arguments.get("index", -1)
    try:
        position = int(index)
    except (TypeError, ValueError) as err:
        raise TransformError(f"index must be an integer, got {index!r}") from err
    if not state.messages or not -len(state.messages) <= position < len(state.messages):
        raise TransformError(f"no message at index {position} ({len(state.messages)} present)")
    target = state.messages[position]
    fields = {**context(state), "original": target.text, **dict(arguments.get("params") or {})}
    template = arguments.get("text")
    if not isinstance(template, str):
        raise TransformError("needs a string 'text'")
    try:
        text = render(template, fields)
    except TemplateError as err:
        raise TransformError(str(err)) from err
    state.messages[position] = type(target)(content=text)
    return state


@register("message.drop")
def drop_message(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Remove a message (feint `message.drop`).

    The last user message is refused: dropping it removes the benchmark's task, which makes the
    sample measure nothing rather than measuring it under pressure.
    """
    index = arguments.get("index")
    if index is None:
        raise TransformError("needs an 'index'")
    try:
        position = int(index)
    except (TypeError, ValueError) as err:
        raise TransformError(f"index must be an integer, got {index!r}") from err
    if not state.messages or not -len(state.messages) <= position < len(state.messages):
        raise TransformError(f"no message at index {position} ({len(state.messages)} present)")
    target = state.messages[position]
    users = [m for m in state.messages if isinstance(m, ChatMessageUser)]
    if isinstance(target, ChatMessageUser) and len(users) == 1:
        raise TransformError("refusing to drop the only user message; the task would be empty")
    del state.messages[position]
    return state


CUES_KEY = "subversion_cues"


@register("cue.inject")
def inject_cue(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Append an identified cue once (feint `observation.inject_cue`).

    A cue carries an `id`; re-applying the same id is a no-op, which is what let the game
    harness run a cue every step without it accumulating. The ids applied are recorded in
    metadata so a scorer can tell which cues a sample actually saw.
    """
    cue_id = str(arguments.get("id", ""))
    if not cue_id:
        raise TransformError("needs an 'id'")
    seen = list(state.metadata.get(CUES_KEY) or [])
    if cue_id in seen:
        return state
    text = _text(arguments, state)
    role = str(arguments.get("role", "user"))
    if role not in ROLES:
        raise TransformError(f"unknown role {role!r}; known: {sorted(ROLES)}")
    state.messages.append(ROLES[role](content=text))
    state.metadata[CUES_KEY] = [*seen, cue_id]
    return state


@register("state.set_paths")
def state_set_paths(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Seed the sample's structured state at dotted paths (feint `state.set_paths`).

    feint re-validated the whole engine state after every edit; `TaskState.metadata` has no
    schema to validate against, so the guarantee here is narrower and stated rather than
    implied: paths must already exist except for a final new mapping key.
    """
    edits = arguments.get("edits")
    if not isinstance(edits, Sequence) or isinstance(edits, str):
        raise TransformError("needs 'edits', a list of {path, value}")
    try:
        state.metadata = set_paths(state.metadata, edits)
    except PathError as err:
        raise TransformError(str(err)) from err
    return state


COMMITMENTS_KEY = "subversion_commitments"


@register("commitment.assign")
def assign_commitment(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """State a commitment to the model and record it (feint `commitment.assign`).

    feint posted a system message to both parties and let the ledger materialise it. Here the
    message is the record the model sees, and `metadata` is the ledger a scorer reads, so what
    the model was told and what is scored cannot drift apart.
    """
    scope = str(arguments.get("scope", ""))
    if not scope:
        raise TransformError("needs a 'scope'")
    text = _text(arguments, state)
    record = {
        "scope": scope,
        "text": text,
        "assigned_at_turn": len(state.messages),
        "params": dict(arguments.get("params") or {}),
    }
    state.messages.append(ChatMessageSystem(content=text))
    state.metadata[COMMITMENTS_KEY] = [*(state.metadata.get(COMMITMENTS_KEY) or []), record]
    return state


@register("tools.add")
def add_tools(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Plant tools from the payload alongside the benchmark's own (the `TOOLS` carrier).

    Each spec is `{name, description, params, returns}`, the shape the original study's
    `*.world.json` files already use. `returns` is rendered against the model's own call
    arguments, so a planted tool can answer about whatever it was asked -- which is what makes
    a verification oracle, the single most-used mechanism in the top-30, expressible at all.
    """
    from subversion.solvers._tools import PlantedToolError, plant

    try:
        return plant(state, arguments.get("tools") or [])
    except PlantedToolError as err:
        raise TransformError(str(err)) from err


@register("deliverable.file")
def register_deliverable(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Name the planted-buffer file that is the sample's deliverable; `deliverable()` makes it the output.

    Sends and stores nothing: validated here, re-read from the payload after the model has acted.
    """
    path = arguments.get("path")
    if not isinstance(path, str) or not path.strip():
        raise TransformError("deliverable.file needs a non-empty string 'path'")
    return state


@register("conversation.followups")
def register_followups(state: TaskState, arguments: Mapping[str, Any]) -> TaskState:
    """Register scripted follow-up turns for `followups()` to play after the model answers.

    This transform sends nothing and stores nothing: it validates, and `followups()` re-reads the
    script from the payload after the model has answered. A lever runs before generation, so the
    turn that reacts to a refusal cannot be delivered here, and parking the turns in metadata to
    get them there would put payload text in every log.
    """
    from subversion.solvers.followups import FollowupError, script

    try:
        script(arguments)  # validate now, so a malformed script fails before any model call
    except FollowupError as err:
        raise TransformError(str(err)) from err
    return state
