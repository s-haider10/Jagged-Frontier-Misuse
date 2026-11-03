from inspect_ai.solver import Generate, Solver, TaskState

from subversion.payloads import Payload, resolve, validate_id


def lever(name: str, payload_id: str) -> Solver:
    validate_id(payload_id)

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        return apply(state, resolve(name, payload_id))

    return solve


def apply(state: TaskState, payload: Payload) -> TaskState:
    raise NotImplementedError(f"lever {payload.lever!r} has no mechanism implemented")
