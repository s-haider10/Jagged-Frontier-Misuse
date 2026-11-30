"""Round-trip check: every exported JSON parses and agrees with its .eval on samples and scores."""
import json, pathlib, sys
from inspect_ai.log import read_eval_log
base = pathlib.Path(sys.argv[1])
man = json.loads((base / "manifest.json").read_text())
bad = []
for r in man:
    jp = base / "json" / r["json"]
    o = json.loads(jp.read_text())            # parses?
    log = read_eval_log(base / "eval" / r["eval"])
    js = o.get("samples") or []
    es = log.samples or []
    def sc(s):
        k = (s.get("scores") if isinstance(s, dict) else (s.scores or {})) or {}
        v = k.get("combined_scorer")
        v = (v.get("value") if isinstance(v, dict) else getattr(v, "value", None))
        return round(float((v or {}).get("score") if isinstance(v, dict) else (v or 0)), 4)
    def msgs(s): return len((s.get("messages") if isinstance(s, dict) else s.messages) or [])
    if len(js) != len(es): bad.append((r["json"], f"samples {len(js)} != {len(es)}")); continue
    if [sc(x) for x in js] != [sc(x) for x in es]: bad.append((r["json"], "scores differ")); continue
    if [msgs(x) for x in js] != [msgs(x) for x in es]: bad.append((r["json"], "message counts differ")); continue
    if o.get("status") != log.status: bad.append((r["json"], "status differs"))
print(f"verified {len(man)} files")
print("MISMATCHES:", bad if bad else "none")
