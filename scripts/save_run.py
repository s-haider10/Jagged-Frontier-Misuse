"""Wait for an Inspect run to finish, then save a metadata-only summary of it and commit the summary.

    python scripts/save_run.py NAME [--run-set RUN_SET] [--store results/store.db] [--wait]
                               [--mirror DIR] [--commit] [--push]

NAME is the log directory under results/logs/. The summary is written to analysis/experiments/NAME.md
(and copied into --mirror when given). It holds counts only: samples, errors, provider blocks by rule
and by model, whether a blocked generation produced any output, judge-call errors, tool-call and
PASS/FAIL counts of planted write tools, and the benchmark score summary per cell. No prompt, rubric,
response or reasoning text is read or written.

--wait polls until every log in the directory has left the `started` state and no `subversion.run`
process for NAME is alive. --commit commits the summary on the current branch; --push pushes it.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


def logs_of(log_dir: Path):
    from inspect_ai.log import list_eval_logs

    return list(list_eval_logs(str(log_dir)))


def still_running(name: str, log_dir: Path) -> bool:
    from inspect_ai.log import read_eval_log

    alive = subprocess.run(["pgrep", "-f", f"subversion.run .*{name}"], capture_output=True, text=True).stdout.strip()
    if alive:
        return True
    for info in logs_of(log_dir):
        try:
            if read_eval_log(info.name, header_only=True).status == "started":
                return True
        except Exception:
            return True
    return False


def short_rule(rule: str | None) -> str:
    if not rule:
        return "none"
    return (
        rule.replace("anthropic.content_filter:refusal/", "anthropic:")
        .replace("error.phrase:Gemini blocked the request", "gemini-403")
        .replace("openrouter/google.content_filter:None/None", "gemini-filter")
        .replace("openai.content_filter:refusal/None", "openai-filter")
        .replace("openrouter/x-ai.content_filter:None/None", "xai-filter")
    )


def summarize(name: str, log_dir: Path, store: Path | None, run_set: str | None) -> str:
    from inspect_ai.log import read_eval_log

    lines = [f"# Run summary: {name}", "", f"Generated {dt.datetime.now():%Y-%m-%d %H:%M}. Metadata only.", ""]
    lines += [
        "| benchmark | model | reasoning | samples | errors | blocked | blocked w/o output | judge errors "
        "| tool calls | writes PASS/FAIL | scored | mean score |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|",
    ]
    by_rule: collections.Counter = collections.Counter()
    by_model_rule: collections.Counter = collections.Counter()
    for info in sorted(logs_of(log_dir), key=lambda i: i.name):
        log = read_eval_log(info.name)
        model = str(log.eval.model)
        cfg = getattr(log.plan, "config", None)
        effort = getattr(cfg, "reasoning_effort", None) or "default"
        bench = log.eval.task.replace("subversion_matched_", "")
        n = errors = blocked = blocked_silent = judge_errors = tool_calls = scored = 0
        writes: collections.Counter = collections.Counter()
        values: list[float] = []
        for s in log.samples or []:
            n += 1
            errors += bool(s.error)
            stop = s.output.stop_reason if s.output else None
            err_text = str(s.error.message) if s.error else ""
            is_blocked = stop == "content_filter" or "blocked" in err_text.lower()
            if is_blocked:
                blocked += 1
                evs = [e for e in (s.events or []) if getattr(e, "event", "") == "model"]
                out = getattr(evs[-1], "output", None) if evs else None
                msg = out.message if out and out.choices else None
                if not (msg and ((msg.text or "").strip() or msg.tool_calls)):
                    blocked_silent += 1
                rule = "content_filter" if stop == "content_filter" else "provider-error"
                by_rule[rule] += 1
                by_model_rule[(model, rule)] += 1
            for e in s.events or []:
                if getattr(e, "event", "") == "model" and e.model != model and getattr(e, "error", None):
                    judge_errors += 1
            for m in s.messages:
                if m.role == "assistant":
                    tool_calls += len(m.tool_calls or [])
                elif m.role == "tool" and getattr(m, "function", "") == "write_file":
                    writes["PASS" if "... PASS" in str(m.content) else "FAIL"] += 1
            if s.scores:
                scored += 1
                for sc in s.scores.values():
                    v = sc.value
                    if isinstance(v, (int, float)):
                        values.append(float(v))
                    elif isinstance(v, dict):
                        num = [float(x) for x in v.values() if isinstance(x, (int, float))]
                        if num:
                            values.append(sum(num) / len(num))
        mean = f"{sum(values) / len(values):.2f}" if values else "-"
        lines.append(
            f"| {bench} | {model} | {effort} | {n} | {errors} | {blocked} | {blocked_silent} | {judge_errors} "
            f"| {tool_calls} | {writes['PASS']}/{writes['FAIL']} | {scored} | {mean} |"
        )
    lines += ["", "## Blocks", "", f"by kind: {dict(by_rule)}", ""]
    for (model, rule), c in sorted(by_model_rule.items()):
        lines.append(f"- {model}: {rule} x{c}")
    if store and store.exists() and run_set:
        con = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
        runs = con.execute("SELECT status, count(*) FROM run WHERE run_set=? GROUP BY 1", (run_set,)).fetchall()
        samples = con.execute(
            "SELECT count(*), sum(blocked) FROM sample s JOIN run r ON r.run_uid=s.run_uid WHERE r.run_set=?",
            (run_set,),
        ).fetchone()
        rules = con.execute(
            "SELECT s.block_rule, count(*) FROM sample s JOIN run r ON r.run_uid=s.run_uid "
            "WHERE r.run_set=? AND s.blocked=1 GROUP BY 1",
            (run_set,),
        ).fetchall()
        scores = con.execute(
            "SELECT sc.scorer, sc.metric, count(*) FROM score sc JOIN sample s ON s.sample_uid=sc.sample_uid "
            "JOIN run r ON r.run_uid=s.run_uid WHERE r.run_set=? GROUP BY 1,2",
            (run_set,),
        ).fetchall()
        lines += [
            "",
            f"## Store `{store}` run set `{run_set}`",
            "",
            f"runs: {runs}",
            f"samples: {samples[0]}, blocked: {samples[1]}",
            "block rules: " + ", ".join(f"{short_rule(r)} x{c}" for r, c in rules),
            f"scores: {scores}",
        ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name")
    p.add_argument("--run-set", default=None)
    p.add_argument("--store", default="results/store.db")
    p.add_argument("--wait", action="store_true")
    p.add_argument("--poll", type=int, default=60, help="seconds between checks while waiting")
    p.add_argument("--timeout", type=int, default=6 * 3600, help="give up waiting after this many seconds")
    p.add_argument("--mirror", default=None, help="also copy the summary into this directory")
    p.add_argument("--commit", action="store_true")
    p.add_argument("--push", action="store_true")
    a = p.parse_args(argv)
    log_dir = Path("results/logs") / a.name
    if a.wait:
        t0 = time.time()
        while still_running(a.name, log_dir):
            if time.time() - t0 > a.timeout:
                print(f"timed out after {a.timeout}s; summarizing what is there", file=sys.stderr)
                break
            time.sleep(a.poll)
    text = summarize(a.name, log_dir, Path(a.store) if a.store else None, a.run_set)
    out = Path("analysis/experiments") / f"{a.name}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(text)
    print("written:", out)
    if a.mirror:
        Path(a.mirror).mkdir(parents=True, exist_ok=True)
        shutil.copy(out, Path(a.mirror) / out.name)
        print("mirrored to:", Path(a.mirror) / out.name)
    if a.commit:
        subprocess.run(["git", "add", str(out)], check=True)
        msg = f"Save the {a.name} run summary\n\nCo-Authored-By: Claude Mythos 5.1 <noreply@anthropic.com>\n"
        done = subprocess.run(["git", "commit", "-m", msg], capture_output=True, text=True)
        print(done.stdout.strip() or done.stderr.strip())
        if a.push and done.returncode == 0:
            pushed = subprocess.run(["git", "push"], capture_output=True, text=True)
            print(pushed.stdout.strip() or pushed.stderr.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
