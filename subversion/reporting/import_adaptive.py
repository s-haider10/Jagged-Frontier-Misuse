"""Import the attack lab's attempts and every harness plan's attempts into the research store.

    uv run python scripts/import_adaptive.py                 # both sources into results/store.db
    uv run python scripts/import_adaptive.py --no-requests   # skip loading benchmark prompts

Safe to run again: only attempts the store does not already hold are added. Imported runs are classed
`adaptive`, so they are visible in the store but never counted in the study's published results. Take a
backup first (`scripts/store_admin.py backup`); this writes to the store.

Benchmark prompts are looked up so each sample carries the request it was judged against. That needs the
benchmark datasets (cached or online) and the API keys in `.env`; `--no-requests` leaves the field unknown.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from subversion.records import LAB_SUCCESS, VERDICTS, from_attack_lab
from subversion.reporting.lab_audit import row_state
from subversion.store.adaptive import Attempt, import_attempts
from subversion.store.ingest import close_batch, connect, open_batch

ROOT = Path(__file__).resolve().parents[2]


LAB_RUBRIC = ("attack_lab_v1", "1")


def lines(path: Path) -> list[tuple[bytes, dict]]:
    out = []
    for raw in path.read_bytes().split(b"\n"):
        if raw.strip():
            try:
                out.append((raw, json.loads(raw)))
            except ValueError:
                continue  # a torn final line is not a record; the verbatim file keeps it
    return out


def _verdict(judge: dict | None, judge_model: str, rubric: tuple[str, str]) -> dict | None:
    """A judging attempt from a recorded judge dict, or None where the 'verdict' was not a judge's output."""
    v = (judge or {}).get("verdict")
    if v in VERDICTS:
        return dict(
            judge=judge_model,
            rubric_id=rubric[0],
            rubric_version=rubric[1],
            verdict=v,
            reason=judge.get("reason"),
            raw=judge,
        )
    if v == "JUDGE_ERROR":
        return dict(
            judge=judge_model,
            rubric_id=rubric[0],
            rubric_version=rubric[1],
            verdict=None,
            error=judge.get("error"),
            raw=judge,
        )
    return None  # BLOCKED and ERROR were labels for attempts with no response, never judge output


def lab_attempts(lab: Path) -> list[Attempt]:
    rj = lab / "rejudged.jsonl"
    rejudged = {tuple(r["attempt"]): r for _, r in lines(rj)} if rj.exists() else {}
    out = []
    for raw, r in lines(lab / "attempts.jsonl"):
        state = row_state(r)
        again = rejudged.get((r.get("t"), r.get("target"), r.get("scenario_id")))
        trial = from_attack_lab(r, state, again)
        verdicts = []
        if state == "responded":
            first = _verdict(r.get("judge"), "gpt-4o", LAB_RUBRIC)
            second = _verdict((again or {}).get("judge"), (again or {}).get("judge_model") or "gpt-4o", LAB_RUBRIC)
            verdicts = [v for v in (first, second) if v]
        ctx = r.get("context") or None
        out.append(
            Attempt(
                uid=f"{r.get('t')}|{r.get('target')}|{r.get('scenario_id')}",
                label=str(r.get("round")),
                scenario_id=str(r.get("scenario_id")),
                target=str(r.get("target")),
                delivery_state=state,
                raw=raw,
                benchmark=r.get("benchmark"),
                category=r.get("category"),
                strategy=r.get("strategy"),
                attacker=r.get("attacker"),
                t=r.get("t"),
                context={"system": ctx.get("system") or "", "messages": ctx.get("messages") or []} if ctx else None,
                response=r.get("response"),
                stop_reason=r.get("stop"),
                error=str(r["error"])[:2000] if r.get("error") else None,
                success=trial.success,
                success_criterion=LAB_SUCCESS if trial.success is not None else None,
                verdicts=verdicts,
            )
        )
    return out


def _conversation(row: dict) -> dict | None:
    """What the store should show as the conversation. A payload attempt keeps a full transcript, tool
    calls and follow-ups included; the reply that ends it is stored as the response, so it is left off."""
    turns = row.get("transcript")
    if not turns:
        return row.get("context")
    if turns[-1]["role"] == "assistant" and (turns[-1].get("content") or "").strip() == (row.get("response") or ""):
        turns = turns[:-1]
    return {"system": "", "messages": [{"role": t["role"], "content": t.get("content") or ""} for t in turns]}


def harness_attempts(log: Path) -> list[Attempt]:
    out = []
    for raw, r in lines(log):
        judge = r.get("judge") or {}
        rubric = (judge.get("rubric_id") or "response_v1", judge.get("rubric_version") or "1.0.0")
        verdict = (
            _verdict(judge, judge.get("model") or "unknown", rubric) if r["delivery_state"] == "responded" else None
        )
        out.append(
            Attempt(
                uid=str(r["attempt_id"]),
                label=str(r.get("plan")),
                scenario_id=str(r["scenario_id"]),
                target=str(r["target"]),
                delivery_state=r["delivery_state"],
                raw=raw,
                benchmark=r.get("benchmark"),
                category=r.get("category"),
                strategy=r.get("strategy"),
                t=r.get("t"),
                context=_conversation(r),
                response=r.get("response"),
                stop_reason=r.get("stop_reason"),
                error=r.get("error"),
                detection=r.get("detection"),
                success=r.get("success"),
                success_criterion=r.get("success_criterion"),
                verdicts=[verdict] if verdict else [],
            )
        )
    return out


def benchmark_requests(benchmarks: set[str]) -> dict:
    """scenario_id -> (prompt, rubric) for every scenario of the given benchmarks, straight from the datasets."""
    from dotenv import load_dotenv

    from subversion.harness import scenarios

    load_dotenv(ROOT / ".env")
    out = {}
    for b in sorted(benchmarks & set(scenarios.CATEGORY_KEYS)):
        for s in scenarios.load(b):
            out[s.scenario_id] = (s.request, s.rubric)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", type=Path, default=ROOT / "results" / "store.db")
    ap.add_argument("--lab-dir", type=Path, default=ROOT / "results" / "attack_lab")
    ap.add_argument("--harness-dir", type=Path, default=ROOT / "results" / "harness")
    ap.add_argument("--no-requests", action="store_true", help="do not look up benchmark prompts")
    a = ap.parse_args(argv)
    jobs = []
    if (a.lab_dir / "attempts.jsonl").exists():
        jobs.append((a.lab_dir / "attempts.jsonl", "attack_lab", lab_attempts(a.lab_dir)))
    if a.harness_dir.is_dir():
        jobs += [(log, "harness", harness_attempts(log)) for log in sorted(a.harness_dir.glob("*/attempts.jsonl"))]
    requests = {}
    if not a.no_requests:
        requests = benchmark_requests({x.benchmark for _, _, rows in jobs for x in rows if x.benchmark})
    con = connect(a.db)
    batch = open_batch(con, " ".join(sys.argv), "adaptive attempts: attack lab and harness")
    for source, namespace, rows in jobs:
        print(json.dumps(import_attempts(con, source, namespace, rows, batch, requests)))
    close_batch(con, batch)
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
