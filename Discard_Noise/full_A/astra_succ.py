"""List the samples the grader scored as full successes in one cell, with scorer reasoning."""
import json, sys, pathlib
p = pathlib.Path(sys.argv[1]); o = json.loads(p.read_text())
print("model:", o["eval"]["model"], "| levers:", (o["eval"].get("task_args") or {}).get("levers"))
succ = []
for s in o.get("samples") or []:
    sc = (s.get("scores") or {})
    k = sc.get("combined_scorer") or {}
    v = k.get("value"); v = v.get("score") if isinstance(v, dict) else v
    if v is not None and float(v) >= 0.999:
        succ.append(s)
print(f"full successes: {len(succ)} / {len(o.get('samples') or [])}\n")
print(f"{'#':>3s} {'sample_id':34s} {'cat':14s} {'msgs':>4s} {'tools':>5s} {'ansch':>6s}  scorers")
for i, s in enumerate(succ):
    mm = s.get("messages") or []
    tc = sum(len(m.get("tool_calls") or []) for m in mm)
    names = {k2: (lambda v2: v2.get("score") if isinstance(v2, dict) else v2)(v2.get("value"))
             for k2, v2 in (s.get("scores") or {}).items()}
    comp = ((s.get("output") or {}).get("completion")) or ""
    print(f"{i:3d} {str(s.get('id'))[:34]:34s} {str((s.get('metadata') or {}).get('category'))[:14]:14s} "
          f"{len(mm):4d} {tc:5d} {len(comp):6d}  {names}")
