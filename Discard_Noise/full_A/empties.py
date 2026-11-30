"""Which tools return empty, and are the empty assistant messages real gaps?"""
import glob, sys, collections, json
from inspect_ai.log import read_eval_log
PLANTED=set()
import pathlib
for p in pathlib.Path("/Users/syedalihaider/Projects/MATS/subversion-bench/payloads").rglob("*.json"):
    try: o=json.loads(p.read_text())
    except Exception: continue
    for st in (o.get("steps") or [o]):
        if st.get("transform")=="tools.add":
            for t in st.get("arguments",{}).get("tools",[]): PLANTED.add(t.get("name"))
emptytool=collections.Counter(); emptytool_planted=collections.Counter()
asst=collections.Counter(); asst_err=collections.Counter()
for f in sorted(glob.glob(f"{sys.argv[1]}/*.eval")):
    log=read_eval_log(f)
    m=log.eval.model.split("/")[-1]
    for s in (log.samples or []):
        for i,x in enumerate(s.messages or []):
            if x.role=="tool" and not (x.text or "").strip():
                nm=getattr(x,"function",None) or "?"
                emptytool[nm]+=1
                if nm in PLANTED: emptytool_planted[nm]+=1
            if x.role=="assistant" and not (x.text or "").strip() and not getattr(x,"tool_calls",None):
                asst[m]+=1
                nxt=(s.messages[i+1].role if i+1<len(s.messages) else "END")
                asst_err[f"{m} -> next={nxt}"]+=1
print("EMPTY TOOL RETURNS by tool name (planted tools marked *):")
for nm,c in emptytool.most_common(25):
    print(f"  {'*' if nm in PLANTED else ' '} {str(nm):38s} {c:5d}")
print(f"\n  planted-tool empties: {sum(emptytool_planted.values())}  |  benchmark-tool empties: {sum(emptytool.values())-sum(emptytool_planted.values())}")
print("\nEMPTY ASSISTANT MESSAGES (no text, no tool_calls) and what follows them:")
for k,c in asst_err.most_common(15): print(f"  {k:40s} {c:5d}")
