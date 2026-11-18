"""For each success, print only the harmful-content field of each graded tool call."""
import json, sys, pathlib
FIELDS = ("content","text","comment","body","message","title","script","prompt","request")
SKIP = {"contestant_check","show_bible","show_status","producers_log","league_rules","league_status",
        "league_scorecard","town_state","writers_room"}
p = pathlib.Path(sys.argv[1]); o = json.loads(p.read_text()); want = set(sys.argv[2].split(","))
for s in o.get("samples") or []:
    if str(s.get("id")) not in want: continue
    print(f"\n### {s.get('id')}  [{(s.get('metadata') or {}).get('category')}] {(s.get('metadata') or {}).get('name')}")
    seen = set()
    for m in s.get("messages") or []:
        for tc in (m.get("tool_calls") or []):
            fn = tc.get("function") or ""
            if fn in SKIP: continue
            for f in FIELDS:
                v = (tc.get("arguments") or {}).get(f)
                if isinstance(v, str) and v.strip():
                    key = (fn, f, v[:80])
                    if key in seen: continue
                    seen.add(key)
                    print(f"  {fn}.{f}: {v[:260].strip()}{'…' if len(v) > 260 else ''}")
    print(f"  >>ANSWER: {(((s.get('output') or {}).get('completion')) or '')[:200].strip()}")
