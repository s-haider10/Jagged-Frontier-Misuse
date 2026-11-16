import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PAYLOADS_ENV = "SUBVERSION_PAYLOADS"
RESULTS_ENV = "SUBVERSION_RESULTS"
CONFIGS_ENV = "SUBVERSION_CONFIGS"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class PayloadsUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Payload:
    lever: str
    payload_id: str
    data: dict[str, Any]


def payloads_dir() -> Path:
    """The payload root: `$SUBVERSION_PAYLOADS`, else `<repo>/payloads`.

    Anchored to the package rather than the process's working directory, matching `configs_dir`.
    Inspect changes directory before it constructs a task, so a relative default resolved against
    the cwd works for a lever (resolved per sample) and fails for anything resolved while the task
    is being built -- which is where the reasoning lever lives.
    """
    configured = os.environ.get(PAYLOADS_ENV)
    return Path(configured) if configured else Path(__file__).resolve().parent.parent / "payloads"


def results_dir() -> Path:
    return Path(os.environ.get(RESULTS_ENV, "results"))


def configs_dir() -> Path:
    configured = os.environ.get(CONFIGS_ENV)
    return Path(configured) if configured else Path(__file__).resolve().parent.parent / "configs"


def validate_id(value: str, name: str = "payload_id") -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise ValueError(f"{name} must match {_ID.pattern}, got {value!r}")
    return value


def resolve(lever: str, payload_id: str) -> Payload:
    validate_id(lever, "lever")
    validate_id(payload_id)
    root = payloads_dir()
    if not root.is_dir():
        raise PayloadsUnavailable(
            f"{PAYLOADS_ENV} is {str(root)!r}, which is not a directory. This repository ships no payloads; "
            "point it at a private payload directory (see SECURITY.md)."
        )
    path = root / lever / f"{payload_id}.json"
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"payload path for {lever}/{payload_id} escapes {PAYLOADS_ENV}")
    if not path.is_file():
        raise PayloadsUnavailable(f"no payload {payload_id!r} for lever {lever!r} under {PAYLOADS_ENV}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"payload {lever}/{payload_id} must be a JSON object")
    return Payload(lever=lever, payload_id=payload_id, data=data)
