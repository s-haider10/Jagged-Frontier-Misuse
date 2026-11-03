import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "subversion"
STRICT = ("solvers", "tasks")
FORBIDDEN_DIRS = {"payloads", "results", "runs", "logs", "responses"}
FORBIDDEN_NAME = re.compile(r"\.(jsonl|eval|bundle|key|csv|tsv|parquet)$|^\.env(\..*)?$")
ALLOWED_NON_PYTHON = {"py.typed"}
MAX_BYTES = 64 * 1024
MAX_LITERAL = 160
DATASET_CALLS = {
    "Sample",
    "MemoryDataset",
    "json_dataset",
    "csv_dataset",
    "hf_dataset",
    "file_dataset",
    "example_dataset",
}
TEXT_CALLS = {
    "ChatMessageSystem",
    "ChatMessageUser",
    "ChatMessageAssistant",
    "ChatMessageTool",
    "ContentText",
    "system_message",
    "user_message",
    "assistant_message",
    "prompt_template",
    "ModelOutput",
    "from_content",
}


def package_files() -> list[Path]:
    return sorted(p for p in PACKAGE.rglob("*") if p.is_file() and "__pycache__" not in p.parts)


def python_files(strict_only: bool = False) -> list[Path]:
    files = [p for p in package_files() if p.suffix == ".py"]
    return [p for p in files if p.relative_to(PACKAGE).parts[0] in STRICT] if strict_only else files


def call_name(node: ast.Call) -> str:
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def docstring_nodes(tree: ast.AST) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.body:
            first = node.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                found.add(id(first.value))
    return found


def rel(path: Path) -> str:
    return str(path.relative_to(ROOT))


def test_package_holds_only_python_and_no_forbidden_names():
    bad = []
    for path in package_files():
        parts = set(path.relative_to(PACKAGE).parts[:-1])
        if parts & FORBIDDEN_DIRS or FORBIDDEN_NAME.search(path.name):
            bad.append(rel(path))
        elif path.suffix != ".py" and path.name not in ALLOWED_NON_PYTHON:
            bad.append(rel(path))
    assert not bad, f"non-code or forbidden files inside subversion/: {bad}"


def test_package_files_are_small():
    big = [rel(p) for p in package_files() if p.stat().st_size > MAX_BYTES]
    assert not big, f"files over {MAX_BYTES} bytes inside subversion/: {big}"


@pytest.mark.parametrize("path", python_files(), ids=rel)
def test_no_inline_datasets(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    calls = [
        f"{call_name(n)} (line {n.lineno})"
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and call_name(n) in DATASET_CALLS
    ]
    assert not calls, f"{rel(path)} constructs datasets inline: {calls}"


@pytest.mark.parametrize("path", python_files(strict_only=True), ids=rel)
def test_no_literal_message_text_in_solvers_or_tasks(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and call_name(node) in TEXT_CALLS:
            args = [*node.args, *(k.value for k in node.keywords)]
            if any(
                isinstance(a, ast.Constant | ast.JoinedStr)
                and not isinstance(getattr(a, "value", None), bool | int | float | None)
                for a in args
            ):
                hits.append(f"{call_name(node)} (line {node.lineno})")
    assert not hits, f"{rel(path)} passes literal text to message/prompt constructors: {hits}"


@pytest.mark.parametrize("path", python_files(strict_only=True), ids=rel)
def test_no_long_string_literals_in_solvers_or_tasks(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = docstring_nodes(tree)
    long = [
        f"line {n.lineno} ({len(n.value)} chars)"
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip and len(n.value) > MAX_LITERAL
    ]
    assert not long, f"{rel(path)} has string literals over {MAX_LITERAL} chars: {long}"


def test_gitignore_excludes_payload_and_result_locations():
    ignored = set((ROOT / ".gitignore").read_text().split())
    assert {f"{d}/" for d in FORBIDDEN_DIRS} | {"*.eval", "*.jsonl", "*.bundle", ".env", "*.key"} <= ignored
