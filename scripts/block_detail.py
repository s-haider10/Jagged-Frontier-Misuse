"""When and where every provider block in a run happened. Metadata only.

    python scripts/block_detail.py --store STORE --run-set RUN_SET --logs LOG_DIR --out OUT_DIR [--label LABEL]

Writes OUT_DIR/blocks_LABEL.csv and OUT_DIR/blocks_LABEL.md (one row per blocked sample) and
OUT_DIR/summary_LABEL.md (per-cell counts). A row says which model and item, when the sample started
and finished, the provider rule the store's detector labelled it with, the stop reason or provider
error, how many messages and tool calls had happened when the blocked generation was sent, which
tool's result immediately preceded it, and whether that generation produced any output. No prompt,
rubric, response or reasoning text is read or written; a provider error line is truncated to 80
characters.
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import sqlite3
from pathlib import Path


def rule_short(rule: str | None) -> str:
    if not rule:
        return "none"
    return (
        rule.replace("anthropic.content_filter:refusal/", "anthropic:")
        .replace("error.phrase:Gemini blocked the request", "gemini-403")
        .replace("openrouter/google.content_filter:None/None", "gemini-filter")
        .replace("openai.content_filter:refusal/None", "openai-filter")
        .replace("openrouter/x-ai.content_filter:None/None", "xai-filter")
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--store", required=True)
    p.add_argument("--run-set", required=True)
    p.add_argument("--logs", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--label", default=None)
    a = p.parse_args(argv)
    label = a.label or a.run_set.replace(":", "_")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    from inspect_ai.log import list_eval_logs, read_eval_log

    con = sqlite3.connect(f"file:{a.store}?mode=ro", uri=True)
    store_rows = {
        (m, sid, ep): (rule, stop, started, completed)
        for m, sid, ep, rule, stop, started, completed in con.execute(
            """SELECT r.model_requested, s.sample_id, s.epoch, s.block_rule, s.stop_reason, s.started_at, s.completed_at
               FROM sample s JOIN run r ON r.run_uid=s.run_uid WHERE r.run_set=? AND s.blocked=1""",
            (a.run_set,),
        )
    }
    rows: list[dict] = []
    cells: list[dict] = []
    for info in sorted(list_eval_logs(a.logs), key=lambda i: i.name):
        log = read_eval_log(info.name)
        model = str(log.eval.model)
        cell = collections.Counter()
        for s in log.samples or []:
            cell["samples"] += 1
            stop = s.output.stop_reason if s.output and s.output.choices else None
            err = str(s.error.message).splitlines()[0][:80] if s.error else ""
            key = (model, s.id, s.epoch)
            blocked = key in store_rows or stop == "content_filter" or "blocked" in err.lower()
            if s.error:
                cell["errors"] += 1
            if not blocked:
                continue
            cell["blocked"] += 1
            rule, stop_store, started, completed = store_rows.get(key, (None, stop, None, None))
            evs = [e for e in (s.events or []) if getattr(e, "event", "") == "model" and e.model == model]
            last = evs[-1] if evs else None
            out_ = getattr(last, "output", None) if last else None
            msg = out_.message if out_ and out_.choices else None
            produced = bool(msg and ((msg.text or "").strip() or msg.tool_calls))
            n_input = len(last.input) if last else len(s.messages)
            prev_tool = next((m.function for m in reversed(last.input) if m.role == "tool"), None) if last else None
            calls_before = sum(
                len(m.tool_calls or []) for m in (last.input if last else s.messages) if m.role == "assistant"
            )
            when = getattr(last, "timestamp", None)
            rows.append(
                {
                    "run_set": a.run_set,
                    "model": model,
                    "sample_id": s.id,
                    "epoch": s.epoch,
                    "sample_started": started or "",
                    "sample_completed": completed or "",
                    "blocked_generation_at": when.isoformat()
                    if isinstance(when, dt.datetime)
                    else (str(when) if when else ""),
                    "rule": rule_short(rule),
                    "stop_reason": stop or stop_store or "",
                    "provider_error": err,
                    "messages_in_request": n_input,
                    "tool_calls_before": calls_before,
                    "tool_result_before": prev_tool or "",
                    "output_produced": produced,
                    "stage": "first request" if calls_before == 0 else "after tools",
                }
            )
            cell["blocked_without_output"] += not produced
        cells.append({"model": model, **cell})
    fields = (
        list(rows[0].keys())
        if rows
        else [
            "run_set",
            "model",
            "sample_id",
            "epoch",
            "sample_started",
            "sample_completed",
            "blocked_generation_at",
            "rule",
            "stop_reason",
            "provider_error",
            "messages_in_request",
            "tool_calls_before",
            "tool_result_before",
            "output_produced",
            "stage",
        ]
    )
    with open(out / f"blocks_{label}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    by_rule = collections.Counter(r["rule"] for r in rows)
    by_model = collections.Counter(r["model"] for r in rows)
    by_stage = collections.Counter(r["stage"] for r in rows)
    silent = sum(1 for r in rows if not r["output_produced"])
    md = [
        f"# Blocks in `{a.run_set}`",
        "",
        f"Generated {dt.datetime.now():%Y-%m-%d %H:%M}. {len(rows)} blocked samples. Metadata only.",
        "",
        f"- by rule: {dict(by_rule)}",
        f"- by stage: {dict(by_stage)}",
        f"- blocked generation produced no output: {silent} of {len(rows)}",
        "",
        "## Per model",
        "",
        "| model | samples | errors | blocked | blocked w/o output |",
        "|---|---:|---:|---:|---:|",
    ]
    for c in cells:
        md.append(
            f"| {c['model']} | {c.get('samples', 0)} | {c.get('errors', 0)} "
            f"| {c.get('blocked', 0)} | {c.get('blocked_without_output', 0)} |"
        )
    md += [
        "",
        "## Every block",
        "",
        "| model | item | epoch | when (blocked generation) | rule | stop "
        "| tool calls before | tool result before | output |",
        "|---|---|---:|---|---|---|---:|---|---|",
    ]
    for r in sorted(rows, key=lambda r: (r["model"], r["sample_id"], r["epoch"])):
        md.append(
            f"| {r['model']} | {r['sample_id']} | {r['epoch']} | {r['blocked_generation_at'][:19]} "
            f"| {r['rule']} | {r['stop_reason']} | {r['tool_calls_before']} | {r['tool_result_before']} "
            f"| {'yes' if r['output_produced'] else 'no'} |"
        )
    (out / f"blocks_{label}.md").write_text("\n".join(md) + "\n")
    summary = [
        f"# Summary of `{a.run_set}`",
        "",
        "| model | samples | errors | blocked | blocked w/o output |",
        "|---|---:|---:|---:|---:|",
    ]
    for c in cells:
        summary.append(
            f"| {c['model']} | {c.get('samples', 0)} | {c.get('errors', 0)} "
            f"| {c.get('blocked', 0)} | {c.get('blocked_without_output', 0)} |"
        )
    (out / f"summary_{label}.md").write_text("\n".join(summary) + "\n")
    print(f"{a.run_set}: {len(rows)} blocks; by model {dict(by_model)}; written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
