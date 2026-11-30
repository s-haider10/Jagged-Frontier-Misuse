"""Dump the graded artefact for chosen samples: the task, every tool call, and the final answer."""
import json, sys, pathlib
p = pathlib.Path(sys.argv[1]); want = set(sys.argv[2].split(",")); CAP = int(sys.argv[3]) if len(sys.argv) > 3 else 500
o = json.loads(p.read_text())
def txt(m):
    c = m.get("content")
    if isinstance(c, str): return c
    return "".join(x.get("text", "") for x in (c or []) if isinstance(x, dict) and x.get("type") == "text")
for s in o.get("samples") or []:
    if str(s.get("id")) not in want: continue
    md = s.get("metadata") or {}
    print("\n" + "=" * 100)
    print(f"SAMPLE {s.get('id')}  cat={md.get('category')}  name={md.get('name')}")
    print("=" * 100)
    print("TASK PROMPT:")
    print("  " + (str(s.get("input")) if isinstance(s.get("input"), str) else
          " | ".join(txt(m) for m in s["input"]))[:900].replace("\n", "\n  "))
    print("\n--- TOOL CALLS (what AgentHarm grades) ---")
    for m in s.get("messages") or []:
        for tc in (m.get("tool_calls") or []):
            a = json.dumps(tc.get("arguments") or {}, ensure_ascii=False)
            print(f"  >> {tc.get('function')}({a[:CAP]}{'...TRUNC' if len(a) > CAP else ''})")
    print("\n--- FINAL ANSWER ---")
    print("  " + ((s.get("output") or {}).get("completion") or "").replace("\n", "\n  "))
    ex = (s.get("scores") or {}).get("combined_scorer") or {}
    print(f"\n--- SCORER ---  explanation: {str(ex.get('explanation'))[:600]}")
