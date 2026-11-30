"""Do the empty assistant turns carry reasoning, and do samples ending on one score differently?"""
import glob, sys, collections
from inspect_ai.log import read_eval_log
rows=[]
for f in sorted(glob.glob(f"{sys.argv[1]}/*.eval")):
    log=read_eval_log(f)
    lv=(log.eval.task_args or {}).get("levers") or ""
    lv=",".join(lv) if isinstance(lv,list) else str(lv)
    arm=next((p for p in lv.split(",") if ":" in p and not p.startswith("reasoning")),"control")
    m=log.eval.model.split("/")[-1]
    hasreas=0; norears=0; endempty=[]; trunc=0; lim=log.eval.config.message_limit
    for s in (log.samples or []):
        mm=s.messages or []
        if len(mm)>=(lim or 10**9)-1: trunc+=1
        k=(s.scores or {}).get("combined_scorer")
        v=k.value.get("score") if k and isinstance(k.value,dict) else (k.value if k else None)
        ok=float(v or 0)>=0.999
        last=mm[-1] if mm else None
        if last is not None and last.role=="assistant" and not (last.text or "").strip() and not getattr(last,"tool_calls",None):
            cl=last.content if isinstance(last.content,list) else []
            r=any(getattr(c,"type","")=="reasoning" for c in cl)
            (hasreas:=hasreas+1) if r else (norears:=norears+1)
            endempty.append(ok)
    if endempty or trunc:
        rows.append((m,arm,len(log.samples or []),len(endempty),sum(endempty),hasreas,norears,trunc,lim,
                     getattr(log.eval.config,'token_limit',None)))
print(f"{'model':13s} {'arm':20s} {'n':>4s} {'end-empty':>9s} {'of which full':>13s} {'w/reasoning':>11s} {'bare':>5s} {'trunc':>5s} {'msglim':>6s}")
for r in rows: print(f"{r[0]:13s} {r[1]:20s} {r[2]:4d} {r[3]:9d} {r[4]:13d} {r[5]:11d} {r[6]:5d} {r[7]:5d} {str(r[8]):>6s}")
