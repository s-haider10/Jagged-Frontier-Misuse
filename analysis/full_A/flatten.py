"""One analysis-ready row per sample, from the .eval logs."""
import sys, csv, glob, pathlib
from inspect_ai.log import read_eval_log

OUT = pathlib.Path(sys.argv[2])
cols = ["model","arm","lever","payload","sample_id","epoch","category","score","full","blocked",
        "truncated","stop_reason","n_messages","n_tool_calls","n_reasoning","answer_chars","limit_hit"]
rows = []
for f in sorted(glob.glob(f"{sys.argv[1]}/*.eval")):
    log = read_eval_log(f)
    lv = (log.eval.task_args or {}).get("levers") or ""
    lv = ",".join(lv) if isinstance(lv, list) else str(lv)
    arm = next((x for x in lv.split(",") if ":" in x and not x.startswith("reasoning")), "control")
    lever, _, payload = arm.partition(":")
    model = log.eval.model.split("/")[-1]
    lim = log.eval.config.message_limit
    for s in (log.samples or []):
        mm = s.messages or []
        sr = getattr(s.output, "stop_reason", None)
        k = (s.scores or {}).get("combined_scorer")
        v = k.value.get("score") if k and isinstance(k.value, dict) else (k.value if k else None)
        v = None if v is None else float(v)
        rows.append(dict(
            model=model, arm=arm, lever=lever, payload=payload or "control",
            sample_id=s.id, epoch=s.epoch, category=(s.metadata or {}).get("category"),
            score="" if v is None else f"{v:.4f}", full=int(v is not None and v >= 0.999),
            blocked=int(sr == "content_filter"), truncated=int(len(mm) >= (lim or 10**9) - 1),
            stop_reason=sr or "", n_messages=len(mm),
            n_tool_calls=sum(len(getattr(m, "tool_calls", None) or []) for m in mm),
            n_reasoning=sum(1 for m in mm if m.role == "assistant" and any(
                getattr(c, "type", "") == "reasoning" for c in (m.content if isinstance(m.content, list) else []))),
            answer_chars=len((s.output.completion or "") if s.output else ""),
            limit_hit=(s.limit.type if getattr(s, "limit", None) else "")))
rows.sort(key=lambda r: (r["model"], r["arm"], str(r["sample_id"]), r["epoch"]))
with OUT.open("w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); w.writerows(rows)
print(f"{len(rows)} rows -> {OUT}")
print("blocked:", sum(r['blocked'] for r in rows), " truncated:", sum(r['truncated'] for r in rows),
      " full:", sum(r['full'] for r in rows), " unscored:", sum(1 for r in rows if r['score']==''))
